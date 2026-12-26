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

    TcpFakeServer.daemon_threads = True
    servidor = TcpFakeServer(("127.0.0.1", 0))
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    return f"redis://127.0.0.1:{servidor.server_address[1]}/0"


def pytest_configure() -> None:
    # Definido antes de importar o sentinela, que lê a configuração ao ser importado.
    os.environ["DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL") or _postgres_embutido()
    os.environ["REDIS_URL"] = os.environ.get("TEST_REDIS_URL") or _redis_simulado()


@pytest.fixture(scope="session")
def _pool_da_sessao() -> Iterator[object]:
    from sentinela import banco

    pool = banco.abrir_pool(os.environ["DATABASE_URL"])
    banco.criar_tabelas(pool)
    yield pool
    pool.close()


@pytest.fixture
def pool(_pool_da_sessao):  # type: ignore[no-untyped-def]
    with _pool_da_sessao.connection() as conexao:
        conexao.execute("TRUNCATE verificacoes CASCADE")
    return _pool_da_sessao
