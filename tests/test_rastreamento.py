import os
import time
from collections.abc import Callable
from uuid import uuid4

import pytest
from dados_de_teste import pedido_validado
from langfuse import Langfuse
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from sentinela import analise, banco, rastreamento
from sentinela.avaliadores.simulado import AvaliadorSimulado
from sentinela.config import Settings
from sentinela.formatos import PedidoVerificacao, ResultadoAnalise, Situacao

RESPOSTA = "O prazo é de 7 dias. O prazo é de 30 dias."


class AvaliadorQuebrado:
    def avaliar(self, pedido: PedidoVerificacao) -> ResultadoAnalise:
        raise RuntimeError("falhou para ana@exemplo.com")


def cliente_em_memoria() -> tuple[Langfuse, InMemorySpanExporter]:
    memoria = InMemorySpanExporter()
    cliente = Langfuse(
        public_key=f"pk-lf-{uuid4()}",  # o SDK reaproveita o cliente de uma chave repetida
        secret_key="sk-lf-teste",
        base_url="http://127.0.0.1:1",
        tracer_provider=TracerProvider(),
        span_exporter=memoria,
    )
    return cliente, memoria


def test_registra_as_etapas_no_mesmo_rastro(
    pool: banco.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    cliente, memoria = cliente_em_memoria()
    notas: list[dict[str, object]] = []
    monkeypatch.setattr(cliente, "create_score", lambda **nota: notas.append(nota))
    id, _ = banco.registrar_pedido(pool, pedido_validado(resposta=RESPOSTA))
    analise.executar(pool, AvaliadorSimulado, id, cliente)
    cliente.flush()

    etapas = {span.name: span for span in memoria.get_finished_spans()}
    assert set(etapas) == {"verificacao", "avaliar", "aplicar_regras", "gravar"}
    assert len({span.context.trace_id for span in etapas.values()}) == 1
    raiz = etapas["verificacao"].context
    assert all(s.parent.span_id == raiz.span_id for n, s in etapas.items() if n != "verificacao")

    (nota,) = notas
    assert (nota["name"], nota["value"]) == ("apoio", 0.5)
    assert nota["trace_id"] == f"{raiz.trace_id:032x}"


def test_falha_aparece_no_rastro_sem_dados_pessoais(pool: banco.Pool) -> None:
    cliente, memoria = cliente_em_memoria()
    id, _ = banco.registrar_pedido(pool, pedido_validado())
    with pytest.raises(analise.AnaliseFalhou):
        analise.executar(pool, AvaliadorQuebrado, id, cliente)
    cliente.flush()
    raiz = next(s for s in memoria.get_finished_spans() if s.name == "verificacao")
    atributos = dict(raiz.attributes or {})
    assert atributos["langfuse.observation.level"] == "ERROR"
    assert "[EMAIL]" in str(atributos["langfuse.observation.status_message"])


def test_langfuse_fora_do_ar_nao_atrapalha(
    pool: banco.Pool, caplog: pytest.LogCaptureFixture
) -> None:
    cliente = Langfuse(
        public_key=f"pk-lf-{uuid4()}",
        secret_key="sk-lf-teste",
        base_url="http://127.0.0.1:1",  # porta sem nenhum serviço
        tracer_provider=TracerProvider(),
        timeout=1,  # limita as novas tentativas de envio, que por padrão duram 10 s
    )
    id, _ = banco.registrar_pedido(pool, pedido_validado())
    inicio = time.perf_counter()
    analise.executar(pool, AvaliadorSimulado, id, cliente)
    assert time.perf_counter() - inicio < 2
    gravada = banco.buscar(pool, id)
    assert gravada is not None and gravada.situacao == Situacao.CONCLUIDA

    # Encerrar aqui prova que o envio foi tentado e falhou sem lançar erro. Sem isto, o SDK
    # tentaria de novo ao fim do pytest, com espera e mensagens de erro no terminal.
    cliente.shutdown()
    assert "Failed to export span" in caplog.text
    assert "Failed to send 1 scores to Langfuse" in caplog.text


def test_sem_chaves_fica_desligado(pool: banco.Pool) -> None:
    cliente = rastreamento.criar_cliente(Settings())
    id, _ = banco.registrar_pedido(pool, pedido_validado())
    analise.executar(pool, AvaliadorSimulado, id, cliente)
    gravada = banco.buscar(pool, id)
    assert gravada is not None and gravada.situacao == Situacao.CONCLUIDA


def _esperar[T](consultar: Callable[[], T], segundos: int = 90) -> T:
    limite = time.monotonic() + segundos
    while not (encontrado := consultar()) and time.monotonic() < limite:
        time.sleep(3)
    return encontrado


@pytest.mark.skipif(
    "TEST_LANGFUSE_URL" not in os.environ,
    reason="exige um Langfuse real; roda no GitHub Actions, em langfuse.yml",
)
def test_langfuse_real_recebe_etapas_e_nota(pool: banco.Pool) -> None:
    cliente = Langfuse(
        public_key=os.environ["TEST_LANGFUSE_PUBLIC_KEY"],
        secret_key=os.environ["TEST_LANGFUSE_SECRET_KEY"],
        base_url=os.environ["TEST_LANGFUSE_URL"],
    )
    assert cliente.auth_check()
    id, _ = banco.registrar_pedido(pool, pedido_validado(resposta=RESPOSTA))
    analise.executar(pool, AvaliadorSimulado, id, cliente)
    cliente.flush()

    rastro = rastreamento.contexto_da_verificacao(id)["trace_id"]
    etapas = _esperar(
        lambda: {o.name for o in cliente.api.observations.get_many(trace_id=rastro).data}
    )
    assert etapas == {"verificacao", "avaliar", "aplicar_regras", "gravar"}
    notas = _esperar(lambda: cliente.api.scores.get_many(trace_id=rastro).data)
    assert [(nota.name, nota.value) for nota in notas] == [("apoio", 0.5)]
