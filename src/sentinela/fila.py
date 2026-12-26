"""Fila de análises com Dramatiq e Redis.

Trabalhador: uv run dramatiq sentinela.fila --processes 1 --threads 4
"""

from functools import lru_cache
from uuid import UUID

import dramatiq
import redis
from dramatiq.brokers.redis import RedisBroker

from sentinela import analise, banco, rastreamento
from sentinela.avaliadores import Avaliador, criar_avaliador
from sentinela.config import settings

# Os limites de tempo evitam que o POST fique preso quando o Redis está fora do ar.
broker = RedisBroker(
    client=redis.Redis.from_url(settings.redis_url, socket_connect_timeout=2, socket_timeout=5)
)
dramatiq.set_broker(broker)


class EnviarRastrosAoEncerrar(dramatiq.Middleware):
    def after_worker_shutdown(self, broker: dramatiq.Broker, worker: dramatiq.Worker) -> None:
        rastreamento.enviar_pendentes()


broker.add_middleware(EnviarRastrosAoEncerrar())


class FilaIndisponivel(Exception):
    pass


@lru_cache
def obter_pool() -> banco.Pool:
    pool = banco.abrir_pool(settings.database_url)
    banco.criar_tabelas(pool)
    return pool


@lru_cache
def obter_avaliador() -> Avaliador:
    return criar_avaliador(settings)


# Quem encerra a análise após 3 falhas é o banco (analise.MAXIMO_TENTATIVAS). O max_retries maior
# cobre falhas de infraestrutura, como o PostgreSQL reiniciando durante a análise.
@dramatiq.actor(
    max_retries=20,
    min_backoff=settings.espera_nova_tentativa_ms,
    max_backoff=60_000,
)
def analisar(id: str) -> None:
    analise.executar(obter_pool(), obter_avaliador, UUID(id))


def enfileirar(id: UUID) -> None:
    try:
        analisar.send(str(id))
    except (redis.RedisError, dramatiq.errors.BrokerError) as erro:
        raise FilaIndisponivel(str(erro)) from erro
