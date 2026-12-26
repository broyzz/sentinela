import json
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from dados_de_teste import interacao
from pydantic import SecretStr

from sentinela import medicao
from sentinela.avaliadores.gemini import VERSAO_PROMPT, AvaliadorGemini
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


# --- Medição com o Gemini: SDK de verdade, respostas HTTP simuladas. Prova que a medição aguenta
# --- limites e quedas, mas não que a integração real funciona.

MODELO = "gemini-3.5-flash-lite"
ROTULOS = {c.pedido.resposta: c.rotulo for c in medicao.montar_casos(CONJUNTO)}


def acertar(requisicao: httpx.Request) -> httpx.Response:
    """Responde com o rótulo certo de cada afirmação."""
    pedido = json.loads(json.loads(requisicao.content)["input"])
    afirmacao = {
        "texto": pedido["resposta"],
        "justificativa": "x",
        "trecho_id": pedido["trechos"][0]["id"],
        "classificacao": ROTULOS[pedido["resposta"]],
    }
    return httpx.Response(200, json=interacao(json.dumps({"afirmacoes": [afirmacao]})))


def limite(cota: str, espera: str = "37s") -> httpx.Response:
    detalhes = [{"violations": [{"quotaId": cota}]}, {"retryDelay": espera}]
    erro = {"code": 429, "message": "quota", "status": "RESOURCE_EXHAUSTED", "details": detalhes}
    return httpx.Response(429, json={"error": erro})


class GeminiFalso:
    """Conta as chamadas e usa `falhas[n]` na chamada n, a partir de 1."""

    def __init__(self) -> None:
        self.chamadas = 0
        self.falhas: dict[int, httpx.Response] = {}

    def __call__(self, requisicao: httpx.Request) -> httpx.Response:
        self.chamadas += 1
        return self.falhas.pop(self.chamadas, None) or acertar(requisicao)


@pytest.fixture
def esperas(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    feitas: list[float] = []
    monkeypatch.setattr(medicao.time, "sleep", feitas.append)
    return feitas


@pytest.fixture
def gemini(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, esperas: list[float]) -> GeminiFalso:
    falso = GeminiFalso()
    cliente = httpx.Client(transport=httpx.MockTransport(falso))
    avaliador = AvaliadorGemini("chave-de-teste", MODELO, cliente)
    monkeypatch.setattr(medicao, "criar_avaliador", lambda _: avaliador)
    monkeypatch.setattr(medicao, "carregar_conjunto", lambda: CONJUNTO)
    monkeypatch.setattr(medicao, "PASTA", tmp_path)
    (tmp_path / "resultados").mkdir()
    return falso


@pytest.fixture
def medir_gemini(monkeypatch: pytest.MonkeyPatch) -> Callable[[], int]:
    monkeypatch.setattr(sys, "argv", ["medicao", "--avaliador", "gemini", "--salvar"])
    return medicao.main


def arquivos(pasta: Path) -> list[str]:
    return sorted(caminho.name for caminho in (pasta / "resultados").iterdir())


def test_gemini_um_comando_mede_com_pausas_e_grava(
    gemini: GeminiFalso,
    medir_gemini: Callable[[], int],
    esperas: list[float],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert medir_gemini() == 0
    assert gemini.chamadas == 60
    assert esperas == [medicao.PAUSA_GEMINI_S] * 59
    assert arquivos(tmp_path) == [f"{MODELO}.json"]
    gravada = medicao.Medicao.model_validate_json(
        (tmp_path / "resultados" / f"{MODELO}.json").read_text(encoding="utf-8")
    )
    assert (gravada.precisao, gravada.cobertura, gravada.acerto_por_tipo) == (1, 1, 1)
    assert gravada.versao_prompt == VERSAO_PROMPT
    assert gravada.custo_medio_usd == pytest.approx(0.0008)
    assert "| 100,0% | 100,0% | 100,0% |" in capsys.readouterr().out


def test_gemini_limite_por_minuto_espera_o_tempo_pedido(
    gemini: GeminiFalso, medir_gemini: Callable[[], int], esperas: list[float]
) -> None:
    gemini.falhas = {2: limite("PerMinute"), 3: httpx.Response(503, json={"error": {}})}
    assert medir_gemini() == 0
    assert gemini.chamadas == 62
    assert [e for e in esperas if e != medicao.PAUSA_GEMINI_S] == [38, medicao.ESPERAS_S[1]]


def test_gemini_limite_diario_para_e_continua_depois(
    gemini: GeminiFalso,
    medir_gemini: Callable[[], int],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gemini.falhas = {21: limite("GenerateRequestsPerDayPerProjectPerModel-FreeTier")}
    assert medir_gemini() == 1
    assert gemini.chamadas == 21  # não insiste
    saida = capsys.readouterr().out
    assert "limite diário" in saida and "20 respostas guardadas" in saida
    (parcial,) = arquivos(tmp_path)
    assert parcial.startswith("parcial-")

    # Simula também uma queda de energia no meio da gravação da última resposta.
    caminho = tmp_path / "resultados" / parcial
    caminho.write_text(caminho.read_text(encoding="utf-8")[:-30], encoding="utf-8")
    assert medir_gemini() == 0
    assert gemini.chamadas == 21 + 41
    assert arquivos(tmp_path) == [f"{MODELO}.json"]


@pytest.mark.parametrize(("codigo", "chamadas"), [(400, 1), (403, 1), (503, 5)])
def test_gemini_so_insiste_em_erro_passageiro(
    codigo: int,
    chamadas: int,
    gemini: GeminiFalso,
    medir_gemini: Callable[[], int],
    tmp_path: Path,
) -> None:
    erro = httpx.Response(codigo, json={"error": {"message": "x"}})
    gemini.falhas = dict.fromkeys(range(1, 10), erro)
    assert medir_gemini() == 1
    assert gemini.chamadas == chamadas
    assert arquivos(tmp_path) == []


def test_esperas_nao_entram_no_tempo_medido(monkeypatch: pytest.MonkeyPatch) -> None:
    relogio = [0.0]
    monkeypatch.setattr(medicao.time, "perf_counter", lambda: relogio[0])
    monkeypatch.setattr(medicao.time, "sleep", lambda s: relogio.__setitem__(0, relogio[0] + s))
    falhou = []

    class FalhaUmaVez(AvaliadorFixo):
        def avaliar(self, pedido: PedidoVerificacao) -> ResultadoAnalise:
            relogio[0] += 2
            if not falhou:
                falhou.append(True)
                raise RuntimeError("queda")
            return super().avaliar(pedido)

    medida = medicao.medir(FalhaUmaVez(C.APOIADA), CONJUNTO, pausa_s=6)
    assert medida.tempo_medio_ms == 2000


def test_gemini_sem_chave_orienta_sem_rastro_de_erro(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["medicao", "--avaliador", "gemini", "--salvar"])
    monkeypatch.setattr(medicao.settings, "gemini_api_key", SecretStr(""))
    assert medicao.main() == 1
    assert "GEMINI_API_KEY" in capsys.readouterr().out
