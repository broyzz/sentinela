"""Rastreamento das análises no Langfuse, que usa OpenTelemetry por baixo.

É opcional: sem as chaves, nada é enviado. Com o Langfuse fora do ar, o envio falha em segundo
plano e a análise segue normalmente.
"""

import logging
from functools import lru_cache
from uuid import UUID

from langfuse import Langfuse
from langfuse.types import TraceContext

from sentinela.config import Settings, settings
from sentinela.formatos import Classificacao, ResultadoAnalise

log = logging.getLogger(__name__)

NOME_DA_NOTA = "apoio"


def criar_cliente(settings: Settings) -> Langfuse:
    publica = settings.langfuse_public_key
    secreta = settings.langfuse_secret_key.get_secret_value()
    ativo = bool(publica and secreta)
    return Langfuse(
        public_key=publica or "desligado",
        secret_key=secreta or "desligado",
        base_url=settings.langfuse_base_url,
        tracing_enabled=ativo,
    )


@lru_cache
def obter_cliente() -> Langfuse:
    return criar_cliente(settings)


def contexto_da_verificacao(id: UUID) -> TraceContext:
    """O mesmo id gera o mesmo rastro, então todas as tentativas aparecem juntas."""
    return {"trace_id": Langfuse.create_trace_id(seed=str(id))}


def calcular_nota(resultado: ResultadoAnalise) -> float | None:
    """Parte das afirmações que é apoiada: de 0 (nenhuma) a 1 (todas)."""
    if not resultado.afirmacoes:
        return None
    apoiadas = sum(a.classificacao == Classificacao.APOIADA for a in resultado.afirmacoes)
    return apoiadas / len(resultado.afirmacoes)


def registrar_nota(cliente: Langfuse, id: UUID, resultado: ResultadoAnalise) -> None:
    nota = calcular_nota(resultado)
    if nota is None:
        return
    try:
        cliente.create_score(
            name=NOME_DA_NOTA,
            value=nota,
            trace_id=contexto_da_verificacao(id)["trace_id"],
            score_id=f"{id}-{NOME_DA_NOTA}",
            data_type="NUMERIC",
        )
    except Exception:
        log.warning("Não foi possível registrar a nota no Langfuse", exc_info=True)


def enviar_pendentes() -> None:
    """Envia o que ainda está na memória. Chamado ao encerrar o trabalhador."""
    try:
        obter_cliente().flush()
    except Exception:
        log.warning("Não foi possível enviar os últimos registros ao Langfuse", exc_info=True)
