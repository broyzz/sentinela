"""Serviços usados pelos testes.

Com TEST_DATABASE_URL e TEST_REDIS_URL (GitHub Actions), usa PostgreSQL e Redis reais.
Sem elas, usa um PostgreSQL embutido e um Redis simulado, para dispensar o Docker.
Nunca usa o banco do .env, porque os testes apagam os dados.
"""

import os
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

PASTA_POSTGRES = Path(__file__).parent.parent / ".pytest_cache" / "postgres"


def _postgres_embutido() -> str:
    import pixeltable_pgserver

    return str(pixeltable_pgserver.get_server(PASTA_POSTGRES, cleanup_mode="stop").get_uri())


def _redis_simulado() -> str:
    from fakeredis import TcpFakeServer

    servidor = TcpFakeServer(("127.0.0.1", 0))
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return f"redis://127.0.0.1:{servidor.server_address[1]}/0"


def pytest_configure() -> None:
    # Definido antes de importar o sentinela, que lê a configuração ao ser importado.
    os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or _postgres_embutido()
    os.environ["AVALIADOR"] = "simulado"
    os.environ["GEMINI_API_KEY"] = ""
    os.environ["LANGFUSE_PUBLIC_KEY"] = ""
    os.environ["LANGFUSE_SECRET_KEY"] = ""
    os.environ["ESPERA_NOVA_TENTATIVA_MS"] = "50"
    os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL") or _redis_simulado()


@pytest.fixture(autouse=True)
def _fila_vazia() -> None:
    from sentinela.fila import broker

    broker.flush_all()


@pytest.fixture(scope="session")
def _pool_da_sessao() -> Iterator[object]:
    from sentinela import banco, fila

    pool = banco.abrir_pool(os.environ["DATABASE_URL"])
    banco.criar_tabelas(pool)
    yield pool
    pool.close()
    if fila.obter_pool.cache_info().currsize:
        fila.obter_pool().close()
    # O Redis simulado mantém uma thread por conexão e só encerra quando elas fecham.
    fila.broker.client.connection_pool.disconnect()


@pytest.fixture
def pool(_pool_da_sessao):  # type: ignore[no-untyped-def]
    with _pool_da_sessao.connection() as conexao:
        conexao.execute("TRUNCATE verificacoes CASCADE")
    return _pool_da_sessao
