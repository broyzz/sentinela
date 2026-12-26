from pathlib import Path

import pytest
import streamlit as st
from dados_de_teste import pedido_validado, resultado
from streamlit.testing.v1 import AppTest

from sentinela import banco
from sentinela.formatos import Classificacao

PAINEL = Path(__file__).parent.parent / "src" / "sentinela" / "painel.py"


@pytest.fixture
def painel(pool: banco.Pool, monkeypatch: pytest.MonkeyPatch) -> AppTest:
    st.cache_resource.clear()
    monkeypatch.setattr(banco, "abrir_pool", lambda _: pool)
    return AppTest.from_file(str(PAINEL), default_timeout=30)


def test_mostra_a_taxa_de_cada_modelo(painel: AppTest, pool: banco.Pool) -> None:
    apoiada, contradita = Classificacao.APOIADA, Classificacao.CONTRADITA
    for modelo, classificacoes in {"a": [apoiada, contradita], "b": [apoiada] * 2}.items():
        id, _ = banco.registrar_pedido(pool, pedido_validado(modelo=modelo))
        banco.concluir(pool, id, resultado(*classificacoes))

    painel.run()
    assert not painel.exception
    tabela = painel.dataframe[0].value
    assert dict(zip(tabela["modelo"], tabela["taxa"], strict=True)) == {"a": 0.5, "b": 0.0}
    assert painel.metric[0].value == "25.0%"
    assert any("O avaliador também erra" in aviso.value for aviso in painel.info)

    painel.multiselect[0].set_value(["a"]).run()
    assert painel.metric[0].value == "50.0%"


def test_sem_dados_orienta_o_uso(painel: AppTest) -> None:
    painel.run()
    assert not painel.exception
    assert "POST /verificacoes" in painel.info[0].value
