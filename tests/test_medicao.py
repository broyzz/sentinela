from collections import Counter
from pathlib import Path

import pytest

from sentinela import medicao
from sentinela.avaliadores.gemini import VERSAO_PROMPT
from sentinela.formatos import Afirmacao, Classificacao, PedidoVerificacao, ResultadoAnalise

C = Classificacao
CONJUNTO = medicao.carregar_conjunto()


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


def test_trava_reprova_queda_alem_da_tolerancia(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(medicao, "PASTA", tmp_path)
    (tmp_path / "resultados").mkdir()
    base = medicao.medir(AvaliadorFixo(C.SEM_APOIO), CONJUNTO)
    referencia = base.model_copy(update={"precisao": 0.85, "cobertura": 0.90})

    assert medicao.conferir(referencia) == 1  # ainda não existe referência
    medicao.salvar(referencia)
    assert medicao.conferir(referencia) == 0
    assert medicao.conferir(referencia.model_copy(update={"cobertura": 0.85})) == 0
    assert medicao.conferir(referencia.model_copy(update={"cobertura": 0.84})) == 1
    assert "cobertura caiu de 90.0% para 84.0%" in capsys.readouterr().out


def test_resultado_publicado_do_gemini_usa_o_prompt_atual() -> None:
    for caminho in (medicao.PASTA / "resultados").glob("gemini-*.json"):
        publicado = medicao.Medicao.model_validate_json(caminho.read_text(encoding="utf-8"))
        assert publicado.versao_prompt == VERSAO_PROMPT, "o prompt mudou: meça de novo com --salvar"
