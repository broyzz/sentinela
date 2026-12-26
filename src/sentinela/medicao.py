"""Mede o detector com o conjunto rotulado.

uv run python -m sentinela.medicao --avaliador simulado
uv run python -m sentinela.medicao --avaliador gemini --salvar
uv run python -m sentinela.medicao --avaliador simulado --conferir  (trava do GitHub Actions)
"""

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel

from sentinela.analise import aplicar_regras
from sentinela.avaliadores import Avaliador, criar_avaliador
from sentinela.config import settings
from sentinela.formatos import Classificacao, PedidoVerificacao, ResultadoAnalise, Trecho

PASTA = Path("avaliacao")
TRECHOS_POR_CASO = 3  # o trecho certo e dois de outros temas, como em uma busca real
TOLERANCIA = 0.05  # queda aceita em cada métrica: cerca de 2 das 40 afirmações com problema
TENTATIVAS = 3
ESPERA_ENTRE_TENTATIVAS_S = 15


class Tema(BaseModel):
    id: str
    pergunta: str
    trecho: str
    afirmacoes: dict[Classificacao, str]


class Conjunto(BaseModel):
    revisao_humana: bool
    aviso: str
    temas: list[Tema]


class Caso(BaseModel):
    pedido: PedidoVerificacao
    rotulo: Classificacao


class Previsao(BaseModel):
    tema: str
    afirmacao: str
    rotulo: Classificacao
    previsto: Classificacao | None  # None quando o avaliador não encontrou nenhuma afirmação


class Medicao(BaseModel):
    data: datetime
    avaliador: str
    versao_prompt: str
    revisao_humana: bool
    total: int
    precisao: float
    cobertura: float
    acerto_por_tipo: float
    matriz: dict[str, dict[str, int]]
    tempo_medio_ms: int
    custo_medio_usd: float | None
    custo_total_usd: float | None
    erros: list[Previsao]


def carregar_conjunto(caminho: Path = PASTA / "conjunto.json") -> Conjunto:
    return Conjunto.model_validate_json(caminho.read_text(encoding="utf-8"))


def montar_casos(conjunto: Conjunto) -> list[Caso]:
    """Cada afirmação vira um pedido, para que o rótulo corresponda a uma única resposta."""
    temas = conjunto.temas
    casos = []
    for posicao, tema in enumerate(temas):
        vizinhos = [temas[(posicao + i) % len(temas)] for i in range(TRECHOS_POR_CASO)]
        trechos = [Trecho(id=vizinho.id, texto=vizinho.trecho) for vizinho in vizinhos]
        for rotulo, afirmacao in tema.afirmacoes.items():
            pedido = PedidoVerificacao(
                origem="medicao",
                modelo="conjunto-rotulado",
                versao_prompt="v1",
                pergunta=tema.pergunta,
                resposta=afirmacao,
                trechos=trechos,
            )
            casos.append(Caso(pedido=pedido, rotulo=rotulo))
    return casos


def resumir(resultado: ResultadoAnalise) -> Classificacao | None:
    """O avaliador pode dividir a frase em várias afirmações: vale a pior classificação."""
    encontradas = {afirmacao.classificacao for afirmacao in resultado.afirmacoes}
    for classificacao in (
        Classificacao.CONTRADITA,
        Classificacao.SEM_APOIO,
        Classificacao.APOIADA,
    ):
        if classificacao in encontradas:
            return classificacao
    return None


def _tem_problema(classificacao: Classificacao | None) -> bool:
    return classificacao in (Classificacao.CONTRADITA, Classificacao.SEM_APOIO)


def _dividir(parte: int, total: int) -> float:
    return round(parte / total, 4) if total else 0.0


def _avaliar_com_repeticao(avaliador: Avaliador, pedido: PedidoVerificacao) -> ResultadoAnalise:
    for tentativa in range(1, TENTATIVAS + 1):
        try:
            return avaliador.avaliar(pedido)
        except Exception as erro:
            if tentativa == TENTATIVAS:
                raise
            print(f"  falhou ({erro}); nova tentativa em {ESPERA_ENTRE_TENTATIVAS_S} s")
            time.sleep(ESPERA_ENTRE_TENTATIVAS_S)
    raise AssertionError("inalcançável")


def medir(avaliador: Avaliador, conjunto: Conjunto, pausa_s: float = 0) -> Medicao:
    """Precisão e cobertura consideram problema tudo o que for `contradita` ou `sem_apoio`."""
    previsoes: list[Previsao] = []
    resultados: list[ResultadoAnalise] = []
    tempos: list[float] = []
    for caso in montar_casos(conjunto):
        inicio = time.perf_counter()
        resultado = _avaliar_com_repeticao(avaliador, caso.pedido)
        tempos.append(time.perf_counter() - inicio)
        aplicar_regras(caso.pedido, resultado)
        resultados.append(resultado)
        previsoes.append(
            Previsao(
                tema=caso.pedido.trechos[0].id,
                afirmacao=caso.pedido.resposta,
                rotulo=caso.rotulo,
                previsto=resumir(resultado),
            )
        )
        time.sleep(pausa_s)

    avisados = [p for p in previsoes if _tem_problema(p.previsto)]
    problemas = [p for p in previsoes if _tem_problema(p.rotulo)]
    certos = sum(_tem_problema(p.rotulo) for p in avisados)
    matriz = {
        rotulo.value: {
            previsto: sum(
                p.rotulo == rotulo and (p.previsto or "nenhuma") == previsto for p in previsoes
            )
            for previsto in [*(c.value for c in Classificacao), "nenhuma"]
        }
        for rotulo in Classificacao
    }
    custos = [r.custo_usd for r in resultados]
    custo_total = None if None in custos else sum(c for c in custos if c is not None)
    return Medicao(
        data=datetime.now(UTC).replace(microsecond=0),
        avaliador=resultados[0].modelo_avaliador,
        versao_prompt=resultados[0].versao_prompt_avaliador,
        revisao_humana=conjunto.revisao_humana,
        total=len(previsoes),
        precisao=_dividir(certos, len(avisados)),
        cobertura=_dividir(certos, len(problemas)),
        acerto_por_tipo=_dividir(sum(p.rotulo == p.previsto for p in previsoes), len(previsoes)),
        matriz=matriz,
        tempo_medio_ms=round(sum(tempos) / len(tempos) * 1000),
        custo_medio_usd=None if custo_total is None else custo_total / len(previsoes),
        custo_total_usd=custo_total,
        erros=[p for p in previsoes if p.rotulo != p.previsto],
    )


def caminho_do_resultado(avaliador: str) -> Path:
    return PASTA / "resultados" / f"{avaliador}.json"


def salvar(medicao: Medicao) -> Path:
    caminho = caminho_do_resultado(medicao.avaliador)
    conteudo = json.dumps(medicao.model_dump(mode="json"), ensure_ascii=False, indent=2)
    caminho.write_text(conteudo + "\n", encoding="utf-8", newline="\n")
    return caminho


def encontrar_pioras(atual: Medicao, referencia: Medicao) -> list[str]:
    """Quedas maiores que a tolerância em relação ao resultado gravado."""
    pioras = []
    for metrica in ("precisao", "cobertura", "acerto_por_tipo"):
        antes, agora = getattr(referencia, metrica), getattr(atual, metrica)
        if round(antes - agora, 4) > TOLERANCIA:
            pioras.append(f"{metrica} caiu de {antes:.1%} para {agora:.1%}")
    return pioras


def conferir(atual: Medicao) -> int:
    """Devolve o código de saída: 1 reprova a mudança no GitHub Actions."""
    caminho = caminho_do_resultado(atual.avaliador)
    if not caminho.exists():
        print(f"\nREPROVADO: não há referência em {caminho}. Grave uma com --salvar.")
        return 1
    referencia = Medicao.model_validate_json(caminho.read_text(encoding="utf-8"))
    pioras = encontrar_pioras(atual, referencia)
    if pioras:
        print(f"\nREPROVADO: o detector piorou além de {TOLERANCIA:.0%}.")
        print("\n".join(f"  - {piora}" for piora in pioras))
        return 1
    print(f"\nAPROVADO: nenhuma métrica caiu mais que {TOLERANCIA:.0%}.")
    return 0


def imprimir(medicao: Medicao) -> None:
    revisao = "com revisão humana" if medicao.revisao_humana else "SEM REVISÃO HUMANA"
    print(f"\n{medicao.avaliador} ({medicao.versao_prompt}), {medicao.total} afirmações, {revisao}")
    print(f"Precisão:        {medicao.precisao:.1%}")
    print(f"Cobertura:       {medicao.cobertura:.1%}")
    print(f"Acerto por tipo: {medicao.acerto_por_tipo:.1%}")
    print(f"Tempo médio:     {medicao.tempo_medio_ms} ms")
    if medicao.custo_total_usd is not None:
        print(f"Custo total:     US$ {medicao.custo_total_usd:.4f}")
    for erro in medicao.erros:
        previsto = erro.previsto or "nenhuma"
        print(f"  [{erro.rotulo.value} -> {previsto}] {erro.tema}: {erro.afirmacao}")


def main() -> int:
    argumentos = argparse.ArgumentParser(description="Mede o detector com o conjunto rotulado")
    argumentos.add_argument("--avaliador", choices=["simulado", "gemini"], default="simulado")
    argumentos.add_argument("--pausa", type=float, default=0, help="segundos entre as chamadas")
    acao = argumentos.add_mutually_exclusive_group()
    acao.add_argument("--salvar", action="store_true", help="grava como referência")
    acao.add_argument("--conferir", action="store_true", help="falha se piorar além da tolerância")
    opcoes = argumentos.parse_args()

    avaliador = criar_avaliador(settings.model_copy(update={"avaliador": opcoes.avaliador}))
    medicao = medir(avaliador, carregar_conjunto(), opcoes.pausa)
    imprimir(medicao)
    if opcoes.salvar:
        print(f"\nResultado gravado em {salvar(medicao)}")
    if opcoes.conferir:
        return conferir(medicao)
    return 0


if __name__ == "__main__":
    sys.exit(main())
