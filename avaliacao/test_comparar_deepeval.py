"""Testa a comparação com o DeepEval de verdade e respostas HTTP simuladas do Gemini.

uv run --group comparacao pytest avaliacao

Fica fora de `tests/` porque o DeepEval é um grupo opcional. Não prova que a integração real
funciona.
"""

import json
from pathlib import Path

import comparar_deepeval
import httpx
import pytest
from google.genai import types
from pydantic import SecretStr

from sentinela import medicao
from sentinela.config import settings
from sentinela.formatos import Classificacao

# Só 4 temas (12 afirmações): o DeepEval cria um cliente por chamada, o que é lento.
COMPLETO = medicao.carregar_conjunto()
CONJUNTO = COMPLETO.model_copy(update={"temas": COMPLETO.temas[:4]})
APOIADAS = {tema.afirmacoes[Classificacao.APOIADA] for tema in CONJUNTO.temas}


class GeminiFalso:
    """Devolve os três passos da métrica: verdades, afirmações e vereditos."""

    def __init__(self) -> None:
        self.chamadas = 0
        self.falhas: dict[int, httpx.Response] = {}
        self.afirmacao = ""

    def __call__(self, requisicao: httpx.Request) -> httpx.Response:
        self.chamadas += 1
        if falha := self.falhas.pop(self.chamadas, None):
            return falha
        corpo = json.loads(requisicao.content)
        texto = corpo["contents"][0]["parts"][0]["text"]
        campo = next(iter(corpo["generationConfig"]["responseSchema"]["properties"]))
        if campo == "claims":
            todas = [a for tema in CONJUNTO.temas for a in tema.afirmacoes.values()]
            self.afirmacao = next(a for a in todas if a in texto)
        veredito = "yes" if self.afirmacao in APOIADAS else "borderline"
        resposta = {
            "truths": {"truths": ["x"]},
            "claims": {"claims": [self.afirmacao]},
            "verdicts": {"verdicts": [{"verdict": veredito, "reason": "x"}]},
        }[campo]
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"role": "model", "parts": [{"text": json.dumps(resposta)}]}}
                ],
                "usageMetadata": {"promptTokenCount": 1000, "candidatesTokenCount": 100},
            },
        )


@pytest.fixture
def esperas(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    feitas: list[float] = []
    monkeypatch.setattr(medicao.time, "sleep", feitas.append)
    return feitas


@pytest.fixture
def gemini(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, esperas: list[float]) -> GeminiFalso:
    falso = GeminiFalso()
    opcoes = types.HttpOptions(httpx_client=httpx.Client(transport=httpx.MockTransport(falso)))
    criar = comparar_deepeval.criar_modelo
    monkeypatch.setattr(
        comparar_deepeval, "criar_modelo", lambda chave: criar(chave, http_options=opcoes)
    )
    monkeypatch.setattr(settings, "gemini_api_key", SecretStr("chave-de-teste"))
    monkeypatch.setattr(settings, "modelo_avaliador", "gemini-3.5-flash-lite")
    monkeypatch.setattr(medicao, "carregar_conjunto", lambda: CONJUNTO)
    monkeypatch.setattr(medicao, "PASTA", tmp_path)
    monkeypatch.setattr("sys.argv", ["comparar_deepeval"])
    (tmp_path / "resultados").mkdir()
    return falso


def limite(cota: str) -> httpx.Response:
    detalhes = [{"violations": [{"quotaId": cota}]}, {"retryDelay": "20s"}]
    erro = {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED", "details": detalhes}
    return httpx.Response(429, json={"error": erro})


def test_mede_espera_para_e_continua(
    gemini: GeminiFalso, esperas: list[float], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gemini.falhas = {5: limite("PerMinute"), 18: limite("RequestsPerDay-FreeTier")}
    assert comparar_deepeval.main() == 1
    assert gemini.chamadas == 18
    assert 21 in esperas and comparar_deepeval.PAUSA_S in esperas
    assert "5 respostas guardadas" in capsys.readouterr().out

    assert comparar_deepeval.main() == 0
    assert gemini.chamadas == 18 + 7 * 3
    (gravado,) = (tmp_path / "resultados").iterdir()
    assert gravado.name == "deepeval-gemini-3.5-flash-lite.json"
    medida = medicao.Medicao.model_validate_json(gravado.read_text(encoding="utf-8"))
    assert (medida.precisao, medida.cobertura) == (1, 1)
    assert medida.versao_prompt == comparar_deepeval.VERSAO
    # Três chamadas de 1.000 tokens de entrada e 100 de saída.
    assert medida.custo_medio_usd == pytest.approx(3 * (1000 * 0.30 + 100 * 2.50) / 1e6)


def test_chave_recusada_para_na_primeira_chamada(gemini: GeminiFalso) -> None:
    erro = {"code": 400, "message": "API key not valid", "status": "INVALID_ARGUMENT"}
    gemini.falhas = {1: httpx.Response(400, json={"error": erro})}
    assert comparar_deepeval.main() == 1
    assert gemini.chamadas == 1
