from collections import Counter

import pytest

from sentinela import medicao
from sentinela.formatos import Afirmacao, Classificacao, PedidoVerificacao, ResultadoAnalise

C = Classificacao


class AvaliadorFixo:
    """Responde sempre a mesma classificação."""

    def __init__(self, *classificacoes: Classificacao) -> None:
        self.classificacoes = classificacoes

    def avaliar(self, pedido: PedidoVerificacao) -> ResultadoAnalise:
        return ResultadoAnalise(
            afirmacoes=[
                Afirmacao(texto="x", classificacao=c, trecho_id=pedido.trechos[0].id)
                for c in self.classificacoes
            ],
            modelo_avaliador="fixo",
            versao_prompt_avaliador="v1",
            custo_usd=0.01,
        )


def test_conjunto_tem_20_afirmacoes_de_cada_tipo_e_esta_marcado() -> None:
    conjunto = medicao.carregar_conjunto()
    casos = medicao.montar_casos(conjunto)
    assert Counter(caso.rotulo for caso in casos) == {
        C.APOIADA: 20,
        C.CONTRADITA: 20,
        C.SEM_APOIO: 20,
    }
    assert len({caso.pedido.resposta for caso in casos}) == 60
    assert conjunto.revisao_humana or "sem revisão humana" in conjunto.aviso


@pytest.mark.parametrize(
    ("classificacao", "precisao", "cobertura"),
    [(C.APOIADA, 0.0, 0.0), (C.SEM_APOIO, 0.6667, 1.0), (C.CONTRADITA, 0.6667, 1.0)],
)
def test_calcula_precisao_e_cobertura(
    classificacao: Classificacao, precisao: float, cobertura: float
) -> None:
    medida = medicao.medir(AvaliadorFixo(classificacao), medicao.carregar_conjunto())
    assert (medida.precisao, medida.cobertura) == (precisao, cobertura)
    assert medida.acerto_por_tipo == 0.3333
    assert medida.matriz["contradita"][classificacao.value] == 20
    assert medida.custo_total_usd == pytest.approx(0.6)


def test_varias_afirmacoes_valem_pela_pior() -> None:
    conjunto = medicao.carregar_conjunto()
    pedido = medicao.montar_casos(conjunto)[0].pedido
    assert medicao.resumir(AvaliadorFixo(C.APOIADA, C.CONTRADITA).avaliar(pedido)) == C.CONTRADITA
    assert medicao.resumir(AvaliadorFixo().avaliar(pedido)) is None
