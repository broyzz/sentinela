from typing import Any

import pytest
from dados_de_teste import pedido
from pydantic import ValidationError

from sentinela.formatos import PedidoVerificacao


def test_aceita_o_formato_da_spec() -> None:
    aceito = PedidoVerificacao.model_validate(pedido(id_externo="abc"))
    assert aceito.id_externo == "abc"
    assert aceito.trechos[0].id == "cdc-art-49"


def test_id_externo_e_opcional_e_trechos_pode_ser_vazio() -> None:
    aceito = PedidoVerificacao.model_validate(pedido(trechos=[]))
    assert aceito.id_externo is None
    assert aceito.trechos == []


def test_aceita_exatamente_os_limites() -> None:
    trechos = [{"id": str(i), "texto": "t"} for i in range(20)]
    PedidoVerificacao.model_validate(pedido(resposta="a" * 10_000, trechos=trechos))


@pytest.mark.parametrize(
    "mudancas",
    [
        {"resposta": "a" * 10_001},
        {"resposta": "   "},
        {"resposta": "a\x00b"},
        {"trechos": [{"id": str(i), "texto": "t"} for i in range(21)]},
        {"trechos": [{"id": "x", "texto": "a"}, {"id": "x", "texto": "b"}]},
        {"modelo": ""},
        {"campo_desconhecido": 1},
        {"id_externo": "ana@exemplo.com"},
        {"id_externo": "529.982.247-25"},
    ],
)
def test_recusa_pedido_invalido(mudancas: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PedidoVerificacao.model_validate(pedido(**mudancas))


def test_oculta_dados_pessoais_em_todos_os_textos() -> None:
    texto = "CPF 529.982.247-25, e-mail ana@exemplo.com"
    aceito = PedidoVerificacao.model_validate(
        pedido(pergunta=texto, resposta=texto, trechos=[{"id": "a", "texto": texto}])
    )
    esperado = "CPF [CPF], e-mail [EMAIL]"
    assert [aceito.pergunta, aceito.resposta, aceito.trechos[0].texto] == [esperado] * 3
