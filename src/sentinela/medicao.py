"""Mede o detector com o conjunto rotulado.

uv run python -m sentinela.medicao --avaliador simulado
uv run python -m sentinela.medicao --avaliador gemini --salvar
uv run python -m sentinela.medicao --avaliador simulado --conferir  (trava do GitHub Actions)

Uma medição interrompida, por exemplo pelo limite diário do nível gratuito, continua de onde parou
quando o mesmo comando é repetido.
"""

import argparse
import hashlib
import json
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ValidationError

from sentinela.analise import aplicar_regras
from sentinela.avaliadores import Avaliador, ConfiguracaoIncompleta, criar_avaliador
from sentinela.avaliadores.gemini import VERSAO_PROMPT
from sentinela.config import settings
from sentinela.formatos import Classificacao, PedidoVerificacao, ResultadoAnalise, Trecho

PASTA = Path("avaliacao")
TRECHOS_POR_CASO = 3  # o trecho certo e dois de outros temas, como em uma busca real
TOLERANCIA = 0.05  # queda aceita em cada métrica: cerca de 2 das 40 afirmações com problema
PAUSA_GEMINI_S = 6.0  # cerca de 10 chamadas por minuto, para caber no nível gratuito
ESPERAS_S = (15, 30, 60, 60)  # antes de cada nova tentativa, se o erro não sugerir um tempo
ERROS_PERMANENTES = {400, 401, 403, 404}  # chave ou modelo inválido: não adianta repetir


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


class RespostaGuardada(BaseModel):
    """Uma linha do arquivo de progresso: a resposta do avaliador, antes das regras."""

    pedido: str
    tempo_s: float
    resultado: ResultadoAnalise


class MedicaoInterrompida(Exception):
    pass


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


def _codigo_http(erro: Exception) -> int | None:
    # A Interactions API usa `status_code`; o `generateContent`, usado pelo DeepEval, usa `code`.
    codigo = getattr(erro, "status_code", None) or getattr(erro, "code", None)
    return codigo if isinstance(codigo, int) else None


def _espera_sugerida(erro: Exception) -> float | None:
    """O Google informa quando tentar de novo: "retryDelay": "37s" ou "retry in 37.2s"."""
    achado = re.search(r"retry(?:Delay\W+| in )(\d+(?:\.\d+)?)s", str(erro), re.IGNORECASE)
    return float(achado[1]) + 1 if achado else None


def _avaliar_com_repeticao(
    avaliador: Avaliador, pedido: PedidoVerificacao
) -> tuple[ResultadoAnalise, float]:
    """Devolve o resultado e o tempo da chamada que deu certo, sem contar as esperas."""
    for espera in (*ESPERAS_S, None):
        inicio = time.perf_counter()
        try:
            return avaliador.avaliar(pedido), time.perf_counter() - inicio
        except Exception as erro:
            codigo = _codigo_http(erro)
            if codigo == 429 and re.search(r"per_?\s?day", str(erro), re.IGNORECASE):
                raise MedicaoInterrompida(
                    "O limite diário do Gemini acabou. Ele é renovado à meia-noite do horário do "
                    f"Pacífico (EUA).\n{erro}"
                ) from erro
            if espera is None or codigo in ERROS_PERMANENTES:
                raise MedicaoInterrompida(f"{type(erro).__name__}: {erro}") from erro
            segundos = _espera_sugerida(erro) or espera
            print(f"  falhou ({str(erro)[:200]}); nova tentativa em {segundos:.0f} s", flush=True)
            time.sleep(segundos)
    raise AssertionError("inalcançável")


def _identificar(pedido: PedidoVerificacao) -> str:
    return hashlib.sha256(pedido.model_dump_json().encode()).hexdigest()


def _ler_progresso(progresso: Path) -> dict[str, RespostaGuardada]:
    guardadas = {}
    if progresso.exists():
        for linha in progresso.read_text(encoding="utf-8").splitlines():
            try:
                guardada = RespostaGuardada.model_validate_json(linha)
            except ValidationError:
                continue  # linha cortada por uma interrupção: a chamada será refeita
            guardadas[guardada.pedido] = guardada
    return guardadas


def caminho_do_progresso(modelo: str, versao_prompt: str) -> Path:
    # O nome inclui a versão do prompt, para nunca misturar respostas de prompts diferentes.
    return PASTA / "resultados" / f"parcial-{modelo}-{versao_prompt}.jsonl"


def medir(
    avaliador: Avaliador, conjunto: Conjunto, pausa_s: float = 0, progresso: Path | None = None
) -> Medicao:
    """Precisão e cobertura consideram problema tudo o que for `contradita` ou `sem_apoio`.

    Com `progresso`, cada resposta é gravada na hora e não é pedida de novo se a medição parar.
    """
    previsoes: list[Previsao] = []
    resultados: list[ResultadoAnalise] = []
    tempos: list[float] = []
    guardadas = _ler_progresso(progresso) if progresso else {}
    casos = montar_casos(conjunto)
    chamou = False
    for numero, caso in enumerate(casos, start=1):
        id = _identificar(caso.pedido)
        guardada = guardadas.get(id)
        if guardada is None:
            if chamou:
                time.sleep(pausa_s)
            chamou = True
            resultado, tempo = _avaliar_com_repeticao(avaliador, caso.pedido)
            guardada = RespostaGuardada(pedido=id, tempo_s=tempo, resultado=resultado)
            if progresso:
                with progresso.open("a", encoding="utf-8", newline="\n") as arquivo:
                    # A quebra vem antes para isolar uma linha cortada por uma interrupção.
                    arquivo.write("\n" + guardada.model_dump_json())
                print(f"  {numero} de {len(casos)}", flush=True)
        resultado = guardada.resultado
        tempos.append(guardada.tempo_s)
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
    # Grava ao lado e troca no fim: uma interrupção não deixa o resultado publicado pela metade.
    temporario = caminho.with_suffix(".tmp")
    temporario.write_text(conteudo + "\n", encoding="utf-8", newline="\n")
    temporario.replace(caminho)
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


def linha_do_readme(medicao: Medicao) -> str:
    """A linha pronta para a tabela de resultados do README."""

    def porcentagem(valor: float) -> str:
        return f"{valor:.1%}".replace(".", ",")

    # O DeepEval não separa `contradita` de `sem_apoio`, então o acerto por tipo não se aplica.
    por_tipo = medicao.acerto_por_tipo if not medicao.avaliador.startswith("deepeval-") else None
    custo = medicao.custo_medio_usd
    colunas = [
        f"`{medicao.avaliador}`",
        f"{medicao.data:%Y-%m-%d}",
        porcentagem(medicao.precisao),
        porcentagem(medicao.cobertura),
        "—" if por_tipo is None else porcentagem(por_tipo),
        f"{medicao.tempo_medio_ms} ms",
        "—" if custo is None else f"US$ {custo:.5f}".replace(".", ","),
    ]
    return f"| {' | '.join(colunas)} |"


def medir_modelo_real(
    avaliador: Avaliador, modelo: str, versao_prompt: str, pausa_s: float, gravar: bool
) -> Medicao | None:
    """Mede com um modelo pago ou limitado, guardando cada resposta. Devolve None se parar."""
    progresso = caminho_do_progresso(modelo, versao_prompt)
    try:
        medicao = medir(avaliador, carregar_conjunto(), pausa_s, progresso)
    except MedicaoInterrompida as erro:
        print(f"\nMEDIÇÃO INTERROMPIDA, nenhum resultado foi publicado. {erro}")
        print(f"{len(_ler_progresso(progresso))} respostas guardadas em {progresso}.")
        print("Repita o mesmo comando para continuar de onde parou.")
        return None
    imprimir(medicao)
    if gravar:
        print(f"\nResultado gravado em {salvar(medicao)}")
        print(f"Linha para a tabela do README:\n{linha_do_readme(medicao)}")
    progresso.unlink(missing_ok=True)
    return medicao


def main() -> int:
    argumentos = argparse.ArgumentParser(description="Mede o detector com o conjunto rotulado")
    argumentos.add_argument("--avaliador", choices=["simulado", "gemini"], default="simulado")
    argumentos.add_argument(
        "--pausa",
        type=float,
        help=f"segundos entre as chamadas (padrão: {PAUSA_GEMINI_S:.0f} com o Gemini)",
    )
    acao = argumentos.add_mutually_exclusive_group()
    acao.add_argument("--salvar", action="store_true", help="grava como referência")
    acao.add_argument("--conferir", action="store_true", help="falha se piorar além da tolerância")
    opcoes = argumentos.parse_args()

    try:
        avaliador = criar_avaliador(settings.model_copy(update={"avaliador": opcoes.avaliador}))
    except ConfiguracaoIncompleta as erro:
        print(erro)
        return 1

    if opcoes.avaliador == "gemini":
        pausa = PAUSA_GEMINI_S if opcoes.pausa is None else opcoes.pausa
        medida = medir_modelo_real(
            avaliador, settings.modelo_avaliador, VERSAO_PROMPT, pausa, opcoes.salvar
        )
        if medida is None:
            return 1
    else:
        medida = medir(avaliador, carregar_conjunto(), opcoes.pausa or 0)
        imprimir(medida)
        if opcoes.salvar:
            print(f"\nResultado gravado em {salvar(medida)}")
    return conferir(medida) if opcoes.conferir else 0


if __name__ == "__main__":
    sys.exit(main())
