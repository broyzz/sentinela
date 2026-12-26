"""Testes da fila com um trabalhador de verdade lendo do Redis."""

import time
from collections.abc import Iterator
from uuid import UUID

import dramatiq
import pytest
import redis
from dados_de_teste import pedido, resultado
from fastapi.testclient import TestClient

from sentinela import analise, banco, fila
from sentinela.formatos import Classificacao, PedidoVerificacao, ResultadoAnalise, Situacao
from sentinela.main import app


class AvaliadorQueFalha:
    """Falha nas primeiras `falhas` chamadas e depois responde."""

    def __init__(self, falhas: int = 0, demora: float = 0) -> None:
        self.falhas, self.demora, self.chamadas = falhas, demora, 0

    def avaliar(self, pedido: PedidoVerificacao) -> ResultadoAnalise:
        self.chamadas += 1
        time.sleep(self.demora)
        if self.chamadas <= self.falhas:
            raise RuntimeError(f"modelo indisponível para ana@exemplo.com ({self.chamadas})")
        return resultado(Classificacao.APOIADA)


@pytest.fixture
def api(pool: banco.Pool) -> Iterator[TestClient]:
    trabalhador = dramatiq.Worker(fila.broker, worker_timeout=50, worker_threads=2)
    trabalhador.start()
    with TestClient(app) as cliente:
        yield cliente
    trabalhador.stop()


def usar(monkeypatch: pytest.MonkeyPatch, avaliador: AvaliadorQueFalha) -> AvaliadorQueFalha:
    monkeypatch.setattr(fila, "obter_avaliador", lambda: avaliador)
    return avaliador


def esperar_fim(pool: banco.Pool, id: str) -> banco.Verificacao:
    limite = time.monotonic() + 15
    while time.monotonic() < limite:
        verificacao = banco.buscar(pool, UUID(id))
        assert verificacao is not None
        if verificacao.situacao != Situacao.PENDENTE:
            return verificacao
        time.sleep(0.05)
    raise AssertionError("a análise não terminou a tempo")


def test_responde_em_menos_de_500_ms_com_modelo_lento(
    api: TestClient, pool: banco.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    usar(monkeypatch, AvaliadorQueFalha(demora=1.5))
    api.get("/health")
    inicio = time.perf_counter()
    recebida = api.post("/verificacoes", json=pedido())
    assert time.perf_counter() - inicio < 0.5
    assert recebida.status_code == 202
    assert esperar_fim(pool, recebida.json()["id"]).situacao == Situacao.CONCLUIDA


def test_termina_na_segunda_tentativa(
    api: TestClient, pool: banco.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    avaliador = usar(monkeypatch, AvaliadorQueFalha(falhas=1))
    verificacao = esperar_fim(pool, api.post("/verificacoes", json=pedido()).json()["id"])
    assert (verificacao.situacao, verificacao.tentativas) == (Situacao.CONCLUIDA, 2)
    assert verificacao.motivo_falha is None
    assert avaliador.chamadas == 2


def test_tres_falhas_encerram_com_o_motivo(
    api: TestClient, pool: banco.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    avaliador = usar(monkeypatch, AvaliadorQueFalha(falhas=99))
    verificacao = esperar_fim(pool, api.post("/verificacoes", json=pedido()).json()["id"])
    assert (verificacao.situacao, verificacao.tentativas) == (Situacao.FALHOU, 3)
    assert verificacao.motivo_falha == "RuntimeError: modelo indisponível para [EMAIL] (3)"
    time.sleep(0.5)  # tempo para uma quarta tentativa indevida aparecer
    assert avaliador.chamadas == 3


def test_pedido_repetido_gera_uma_so_analise(
    api: TestClient, pool: banco.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    avaliador = usar(monkeypatch, AvaliadorQueFalha(demora=0.2))
    ids = {api.post("/verificacoes", json=pedido(id_externo="x")).json()["id"] for _ in range(3)}
    assert len(ids) == 1
    esperar_fim(pool, ids.pop())
    time.sleep(0.3)
    assert avaliador.chamadas == 1


def test_mensagem_entregue_de_novo_nao_repete_a_analise(pool: banco.Pool) -> None:
    avaliador = AvaliadorQueFalha()
    id, _ = banco.registrar_pedido(pool, PedidoVerificacao.model_validate(pedido()))
    analise.executar(pool, lambda: avaliador, id)
    analise.executar(pool, lambda: avaliador, id)
    assert avaliador.chamadas == 1


def test_fila_fora_do_ar_recusa_o_pedido_e_permite_reenviar(
    api: TestClient, pool: banco.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    def sem_redis(*_: object) -> None:
        raise redis.ConnectionError("recusado")

    with monkeypatch.context() as troca:
        troca.setattr(fila.analisar, "send", sem_redis)
        assert api.post("/verificacoes", json=pedido(id_externo="y")).status_code == 503
    assert banco.listar(pool) == []

    reenviada = api.post("/verificacoes", json=pedido(id_externo="y"))
    assert reenviada.status_code == 202
    assert esperar_fim(pool, reenviada.json()["id"]).situacao == Situacao.CONCLUIDA
