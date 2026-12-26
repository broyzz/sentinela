"""Executa a análise de uma verificação e grava o resultado."""

import logging
import time
from uuid import UUID

from sentinela import banco
from sentinela.avaliadores import Avaliador
from sentinela.formatos import Situacao
from sentinela.privacidade import ocultar_dados_pessoais

log = logging.getLogger(__name__)

MAXIMO_TENTATIVAS = 3
LIMITE_MOTIVO = 500


class AnaliseFalhou(Exception):
    """A tentativa falhou e ainda é possível tentar de novo."""


def executar(pool: banco.Pool, avaliador: Avaliador, id: UUID) -> None:
    pedido = banco.carregar_pendente(pool, id)
    if pedido is None:
        log.info("Verificação %s já terminou ou não existe; nada a fazer", id)
        return

    inicio = time.perf_counter()
    try:
        resultado = avaliador.avaliar(pedido)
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
