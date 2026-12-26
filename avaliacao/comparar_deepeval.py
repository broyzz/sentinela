"""Mede o DeepEval com o mesmo conjunto, para comparar com o avaliador do projeto.

uv run --group comparacao python avaliacao/comparar_deepeval.py

A métrica de fidelidade do DeepEval só diz se há problema, sem separar `contradita` de
`sem_apoio`. Por isso, compare apenas precisão, cobertura, tempo e custo.
Faz cerca de 180 chamadas ao modelo: três por afirmação. Se parar no meio, repita o comando para
continuar de onde parou.
"""

import argparse
import os
import sys

# Definidos antes de importar a biblioteca.
os.environ["DEEPEVAL_TELEMETRY_OPT_OUT"] = "1"
os.environ["DEEPEVAL_RETRY_MAX_ATTEMPTS"] = "1"  # quem espera e repete é a medição

from deepeval import __version__ as versao_deepeval
from deepeval.metrics import FaithfulnessMetric
from deepeval.models import DeepEvalBaseLLM, GeminiModel
from deepeval.test_case import LLMTestCase

from sentinela import medicao
from sentinela.avaliadores.gemini import PRECOS
from sentinela.config import settings
from sentinela.formatos import Afirmacao, Classificacao, PedidoVerificacao, ResultadoAnalise

VERSAO = f"faithfulness-{versao_deepeval}"
CHAMADAS_POR_AFIRMACAO = 3
PAUSA_S = CHAMADAS_POR_AFIRMACAO * medicao.PAUSA_GEMINI_S


class AvaliadorDeepEval:
    def __init__(self, modelo: DeepEvalBaseLLM) -> None:
        self.modelo = modelo

    def avaliar(self, pedido: PedidoVerificacao) -> ResultadoAnalise:
        metrica = FaithfulnessMetric(
            model=self.modelo,
            include_reason=False,
            async_mode=False,
            penalize_ambiguous_claims=True,  # sem isto, `sem_apoio` contaria como correto
        )
        nota = metrica.measure(
            LLMTestCase(
                input=pedido.pergunta,
                actual_output=pedido.resposta,
                retrieval_context=[trecho.texto for trecho in pedido.trechos],
            ),
            _show_indicator=False,
        )
        fiel = nota == 1
        return ResultadoAnalise(
            afirmacoes=[
                Afirmacao(
                    texto=pedido.resposta,
                    classificacao=Classificacao.APOIADA if fiel else Classificacao.SEM_APOIO,
                    trecho_id=pedido.trechos[0].id,
                )
            ],
            modelo_avaliador=f"deepeval-{self.modelo.get_model_name()}".split(" ")[0],
            versao_prompt_avaliador=VERSAO,
            custo_usd=metrica.evaluation_cost,
        )


def criar_modelo(chave: str, **opcoes_do_cliente: object) -> GeminiModel:
    preco_entrada, preco_saida = PRECOS.get(settings.modelo_avaliador, (None, None))
    return GeminiModel(
        model=settings.modelo_avaliador,
        api_key=chave,
        cost_per_input_token=preco_entrada / 1e6 if preco_entrada else None,
        cost_per_output_token=preco_saida / 1e6 if preco_saida else None,
        **opcoes_do_cliente,
    )


def main() -> int:
    argumentos = argparse.ArgumentParser(description="Mede o DeepEval com o conjunto rotulado")
    argumentos.add_argument(
        "--pausa", type=float, default=PAUSA_S, help="segundos entre as afirmações"
    )
    opcoes = argumentos.parse_args()
    chave = settings.gemini_api_key.get_secret_value()
    if not chave:
        print("Defina GEMINI_API_KEY no .env para fazer a comparação.")
        return 1
    resultado = medicao.medir_modelo_real(
        AvaliadorDeepEval(criar_modelo(chave)),
        f"deepeval-{settings.modelo_avaliador}",
        VERSAO,
        opcoes.pausa,
        gravar=True,
    )
    return 0 if resultado else 1


if __name__ == "__main__":
    sys.exit(main())
