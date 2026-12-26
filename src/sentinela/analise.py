"""Executa a análise de uma verificação e grava o resultado."""

import logging
import time
from collections.abc import Callable
from uuid import UUID

from langfuse import Langfuse

from sentinela import banco, indicadores, rastreamento
from sentinela.avaliadores import Avaliador
from sentinela.config import settings
from sentinela.formatos import Classificacao, PedidoVerificacao, ResultadoAnalise, Situacao
from sentinela.privacidade import ocultar_dados_pessoais

log = logging.getLogger(__name__)

MAXIMO_TENTATIVAS = 3
LIMITE_MOTIVO = 500


class AnaliseFalhou(Exception):
    """A tentativa falhou e ainda é possível tentar de novo."""


def aplicar_regras(pedido: PedidoVerificacao, resultado: ResultadoAnalise) -> None:
    """Corrige o que pode ser conferido sem modelo: apoio ou contradição exige um trecho real."""
    ids = {trecho.id for trecho in pedido.trechos}
    for afirmacao in resultado.afirmacoes:
        if afirmacao.classificacao == Classificacao.SEM_APOIO:
            afirmacao.trecho_id = None
        elif afirmacao.trecho_id not in ids:
            afirmacao.justificativa = (
                f"O avaliador respondeu {afirmacao.classificacao.value!r} sem indicar um trecho "
                f"existente. {afirmacao.justificativa}"
            ).strip()
            afirmacao.classificacao = Classificacao.SEM_APOIO
            afirmacao.trecho_id = None


def executar(
    pool: banco.Pool,
    obter_avaliador: Callable[[], Avaliador],
    id: UUID,
    rastreador: Langfuse | None = None,
) -> None:
    # Recebe a função, e não o avaliador, para que um erro de configuração (como a chave
    # ausente) também apareça no motivo da falha.
    pedido = banco.carregar_pendente(pool, id)
    if pedido is None:
        log.info("Verificação %s já terminou ou não existe; nada a fazer", id)
        return

    rastreador = rastreador or rastreamento.obter_cliente()
    with rastreador.start_as_current_observation(
        name="verificacao",
        trace_context=rastreamento.contexto_da_verificacao(id),
        input={"pergunta": pedido.pergunta, "resposta": pedido.resposta},
        metadata={
            "verificacao_id": str(id),
            "origem": pedido.origem,
            "modelo": pedido.modelo,
            "versao_prompt": pedido.versao_prompt,
        },
    ) as raiz:
        try:
            resultado = _avaliar(rastreador, obter_avaliador, pedido)
        except Exception as erro:
            motivo = ocultar_dados_pessoais(f"{type(erro).__name__}: {erro}")
            motivo = motivo.replace("\x00", "")[:LIMITE_MOTIVO]
            raiz.update(level="ERROR", status_message=motivo)
            situacao = banco.registrar_falha(pool, id, motivo, MAXIMO_TENTATIVAS)
            if situacao == Situacao.PENDENTE:
                raise AnaliseFalhou(motivo) from erro
            log.error("Verificação %s falhou após %d tentativas: %s", id, MAXIMO_TENTATIVAS, motivo)
            return

        with rastreador.start_as_current_observation(name="gravar"):
            gravou = banco.concluir(pool, id, resultado)
        raiz.update(output=[a.model_dump(mode="json") for a in resultado.afirmacoes])

    if gravou:
        rastreamento.registrar_nota(rastreador, id, resultado)
        log.info(
            "Verificação %s concluída: %d afirmações em %d ms",
            id,
            len(resultado.afirmacoes),
            resultado.tempo_ms,
        )
        try:
            indicadores.alertar_se_passar_do_limite(
                pool, settings, pedido.modelo, pedido.versao_prompt
            )
        except Exception:
            # O resultado já está gravado: um erro aqui não pode repetir a análise.
            log.exception("Não foi possível conferir o limite do alerta")


def _avaliar(
    rastreador: Langfuse, obter_avaliador: Callable[[], Avaliador], pedido: PedidoVerificacao
) -> ResultadoAnalise:
    with rastreador.start_as_current_observation(
        name="avaliar",
        as_type="generation",
        input=pedido.model_dump(include={"resposta", "trechos"}),
    ) as etapa:
        inicio = time.perf_counter()
        resultado = obter_avaliador().avaliar(pedido)
        resultado.tempo_ms = round((time.perf_counter() - inicio) * 1000)
        etapa.update(
            model=resultado.modelo_avaliador,
            version=resultado.versao_prompt_avaliador,
            output=[a.model_dump(mode="json") for a in resultado.afirmacoes],
            usage_details={"input": resultado.tokens_entrada, "output": resultado.tokens_saida},
            cost_details=None if resultado.custo_usd is None else {"total": resultado.custo_usd},
        )
    with rastreador.start_as_current_observation(name="aplicar_regras"):
        aplicar_regras(pedido, resultado)
    return resultado
