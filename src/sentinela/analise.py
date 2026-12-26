"""Executa a análise de uma verificação e grava o resultado."""

import logging
import time
from collections.abc import Callable
from uuid import UUID

from sentinela import banco
from sentinela.avaliadores import Avaliador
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


def executar(pool: banco.Pool, obter_avaliador: Callable[[], Avaliador], id: UUID) -> None:
    # Recebe a função, e não o avaliador, para que um erro de configuração (como a chave
    # ausente) também apareça no motivo da falha.
    pedido = banco.carregar_pendente(pool, id)
    if pedido is None:
        log.info("Verificação %s já terminou ou não existe; nada a fazer", id)
        return

    inicio = time.perf_counter()
    try:
        resultado = obter_avaliador().avaliar(pedido)
        aplicar_regras(pedido, resultado)
    except Exception as erro:
        motivo = ocultar_dados_pessoais(f"{type(erro).__name__}: {erro}")[:LIMITE_MOTIVO]
        motivo = motivo.replace("\x00", "")
        situacao = banco.registrar_falha(pool, id, motivo, MAXIMO_TENTATIVAS)
        if situacao == Situacao.PENDENTE:
            raise AnaliseFalhou(motivo) from erro
        log.error("Verificação %s falhou após %d tentativas: %s", id, MAXIMO_TENTATIVAS, motivo)
        return

    resultado.tempo_ms = round((time.perf_counter() - inicio) * 1000)
    if banco.concluir(pool, id, resultado):
        log.info(
            "Verificação %s concluída: %d afirmações em %d ms",
            id,
            len(resultado.afirmacoes),
            resultado.tempo_ms,
        )
