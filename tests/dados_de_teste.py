"""Dados usados por vários testes."""

from typing import Any

from sentinela.formatos import Afirmacao, Classificacao, PedidoVerificacao, ResultadoAnalise


def pedido(**mudancas: Any) -> dict[str, Any]:
    return {
        "origem": "consulta-legal",
        "modelo": "modelo-a",
        "versao_prompt": "v1",
        "pergunta": "Qual é o prazo?",
        "resposta": "O prazo é de 7 dias.",
        "trechos": [{"id": "cdc-art-49", "texto": "prazo de 7 dias"}],
    } | mudancas


def pedido_validado(**mudancas: Any) -> PedidoVerificacao:
    return PedidoVerificacao.model_validate(pedido(**mudancas))


def resultado(*classificacoes: Classificacao) -> ResultadoAnalise:
    return ResultadoAnalise(
        afirmacoes=[
            Afirmacao(texto=f"afirmação {i}", classificacao=c) for i, c in enumerate(classificacoes)
        ],
        modelo_avaliador="simulado",
        versao_prompt_avaliador="teste",
        tempo_ms=12,
        tokens_entrada=100,
        tokens_saida=20,
        custo_usd=0.001,
    )


def interacao(texto: str, situacao: str = "completed") -> dict[str, Any]:
    """Resposta da Interactions API do Gemini."""
    return {
        "id": "x",
        "status": situacao,
        "model": "gemini-3.5-flash-lite",
        "steps": [{"type": "model_output", "content": [{"type": "text", "text": texto}]}],
        "usage": {
            "total_input_tokens": 1000,
            "total_output_tokens": 150,
            "total_thought_tokens": 50,
        },
    }
