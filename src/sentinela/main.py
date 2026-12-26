"""API que recebe respostas de IA para conferir e devolve o resultado."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status

from sentinela import banco, fila
from sentinela.config import settings
from sentinela.formatos import PedidoVerificacao, Verificacao, VerificacaoRecebida

logging.basicConfig(
    level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)

log = logging.getLogger(__name__)


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI) -> AsyncIterator[None]:
    app.state.pool = banco.abrir_pool(settings.database_url)
    banco.criar_tabelas(app.state.pool)
    yield
    app.state.pool.close()


app = FastAPI(title="Sentinela", lifespan=ciclo_de_vida)


def obter_pool(request: Request) -> banco.Pool:
    pool: banco.Pool = request.app.state.pool
    return pool


PoolDoBanco = Annotated[banco.Pool, Depends(obter_pool)]


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/verificacoes", status_code=status.HTTP_202_ACCEPTED)
def receber(pedido: PedidoVerificacao, pool: PoolDoBanco) -> VerificacaoRecebida:
    """Registra o pedido e responde na hora. A análise acontece depois, em segundo plano."""
    id, novo = banco.registrar_pedido(pool, pedido)
    if novo:
        try:
            fila.enfileirar(id)
        except fila.FilaIndisponivel as erro:
            # Sem remover, o reenvio acharia este registro e a análise nunca aconteceria.
            banco.remover_pendente(pool, id)
            log.error("Fila indisponível; pedido recusado: %s", erro)
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE, "Fila indisponível. Envie de novo."
            ) from erro
    return VerificacaoRecebida(id=id)


@app.get("/verificacoes/{id}")
def consultar(id: UUID, pool: PoolDoBanco) -> Verificacao:
    verificacao = banco.buscar(pool, id)
    if verificacao is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Verificação não encontrada")
    return verificacao


@app.get("/verificacoes")
def listar(
    pool: PoolDoBanco,
    modelo: str | None = None,
    versao_prompt: str | None = None,
    limite: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[Verificacao]:
    """Mais recentes primeiro, com filtro por modelo avaliado e versão do prompt."""
    return banco.listar(pool, modelo, versao_prompt, limite)
