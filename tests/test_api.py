from collections.abc import Iterator
from uuid import uuid4

import pytest
from dados_de_teste import pedido, resultado
from fastapi.testclient import TestClient

from sentinela import banco
from sentinela.formatos import Classificacao
from sentinela.main import app


@pytest.fixture
def api(pool: banco.Pool) -> Iterator[TestClient]:
    with TestClient(app) as cliente:
        yield cliente


def test_health(api: TestClient) -> None:
    assert api.get("/health").json() == {"status": "ok"}


def test_recebe_e_consulta(api: TestClient) -> None:
    recebida = api.post("/verificacoes", json=pedido())
    assert recebida.status_code == 202
    assert set(recebida.json()) == {"id"}

    consulta = api.get(f"/verificacoes/{recebida.json()['id']}")
    assert consulta.status_code == 200
    assert consulta.json()["situacao"] == "pendente"


def test_mesmo_id_externo_recebe_o_mesmo_id(api: TestClient) -> None:
    ids = [api.post("/verificacoes", json=pedido(id_externo="x")).json()["id"] for _ in range(2)]
    assert ids[0] == ids[1]


def test_consulta_mostra_as_afirmacoes(api: TestClient, pool: banco.Pool) -> None:
    id = api.post("/verificacoes", json=pedido()).json()["id"]
    banco.concluir(pool, id, resultado(Classificacao.CONTRADITA))
    corpo = api.get(f"/verificacoes/{id}").json()
    assert corpo["situacao"] == "concluida"
    assert corpo["afirmacoes"][0]["classificacao"] == "contradita"


def test_filtra_por_modelo_e_versao(api: TestClient) -> None:
    for modelo in ("a", "b"):
        api.post("/verificacoes", json=pedido(modelo=modelo))
    lista = api.get("/verificacoes", params={"modelo": "a", "versao_prompt": "v1"}).json()
    assert [v["modelo"] for v in lista] == ["a"]
    assert api.get("/verificacoes", params={"versao_prompt": "v9"}).json() == []


def test_erros_de_entrada(api: TestClient) -> None:
    assert api.post("/verificacoes", json=pedido(resposta="a" * 10_001)).status_code == 422
    assert api.get("/verificacoes/nao-e-uuid").status_code == 422
    assert api.get(f"/verificacoes/{uuid4()}").status_code == 404
