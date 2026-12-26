"""Avaliador por regras de texto, sem chamar nenhum modelo.

Serve para testes, demonstração e para a trava do GitHub Actions. Compara palavras, números e
negações, então não entende sinônimos. Não substitui o avaliador com modelo real.
"""

import re
import unicodedata

from sentinela.formatos import (
    Afirmacao,
    Classificacao,
    PedidoVerificacao,
    ResultadoAnalise,
    Trecho,
)

VERSAO_REGRAS = "regras-v1"
COBERTURA_MINIMA = 0.6  # parte das palavras da afirmação que precisa estar no trecho

_FIM_DE_FRASE = re.compile(r"(?<=[.!?])\s+(?=[A-ZÀ-Ý])|\n+")
_NUMERO = re.compile(r"\d+(?:[.,]\d+)*")
_NEGACOES = {"nao", "nunca", "sem", "nenhum", "nenhuma", "vedado", "proibido"}
_PALAVRAS_COMUNS = set(
    [
        "a",
        "o",
        "as",
        "os",
        "um",
        "uma",
        "de",
        "do",
        "da",
        "dos",
        "das",
        "em",
        "no",
        "na",
        "nos",
        "nas",
        "por",
        "para",
        "com",
        "e",
        "ou",
        "que",
        "se",
        "ao",
        "aos",
        "é",
        "ser",
        "ter",
        "foi",
        "sao",
        "esta",
        "pelo",
        "pela",
        "seu",
        "sua",
        "ate",
        "como",
    ]
)


def separar_afirmacoes(resposta: str) -> list[str]:
    frases = (frase.strip() for frase in _FIM_DE_FRASE.split(resposta))
    return [frase for frase in frases if re.search(r"\w", frase)]


def _normalizar(texto: str) -> str:
    sem_acento = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in sem_acento if not unicodedata.combining(c))


def _palavras(texto: str) -> set[str]:
    """Palavras sem acento, números, negações nem plural simples."""
    todas = re.findall(r"[a-z]+", _normalizar(texto))
    return {p.rstrip("s") for p in todas if p not in _PALAVRAS_COMUNS | _NEGACOES}


def _tem_negacao(texto: str) -> bool:
    return not _NEGACOES.isdisjoint(re.findall(r"[a-z]+", _normalizar(texto)))


def classificar(afirmacao: str, trechos: list[Trecho]) -> Afirmacao:
    palavras = _palavras(afirmacao)

    def cobertura(trecho: Trecho) -> float:
        return len(palavras & _palavras(trecho.texto)) / len(palavras) if palavras else 0.0

    melhor = max(trechos, key=cobertura, default=None)
    if melhor is None or cobertura(melhor) < COBERTURA_MINIMA:
        return Afirmacao(
            texto=afirmacao,
            classificacao=Classificacao.SEM_APOIO,
            justificativa="Nenhum trecho trata do assunto.",
        )

    numeros_novos = set(_NUMERO.findall(afirmacao)) - set(_NUMERO.findall(melhor.texto))
    if numeros_novos:
        classificacao = Classificacao.CONTRADITA
        justificativa = f"Número ausente no trecho: {', '.join(sorted(numeros_novos))}."
    elif _tem_negacao(afirmacao) != _tem_negacao(melhor.texto):
        classificacao = Classificacao.CONTRADITA
        justificativa = "A afirmação nega o trecho, ou o contrário."
    else:
        classificacao = Classificacao.APOIADA
        justificativa = "As palavras e os números coincidem com o trecho."
    return Afirmacao(
        texto=afirmacao,
        classificacao=classificacao,
        trecho_id=melhor.id,
        justificativa=justificativa,
    )


class AvaliadorSimulado:
    def avaliar(self, pedido: PedidoVerificacao) -> ResultadoAnalise:
        frases = separar_afirmacoes(pedido.resposta)
        return ResultadoAnalise(
            afirmacoes=[classificar(frase, pedido.trechos) for frase in frases],
            modelo_avaliador="simulado",
            versao_prompt_avaliador=VERSAO_REGRAS,
            custo_usd=0.0,
        )
