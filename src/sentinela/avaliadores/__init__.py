"""Avaliadores que separam a resposta em afirmações e classificam cada uma."""

from typing import Protocol

from sentinela.avaliadores.gemini import AvaliadorGemini
from sentinela.avaliadores.simulado import AvaliadorSimulado
from sentinela.config import Settings
from sentinela.formatos import PedidoVerificacao, ResultadoAnalise


class Avaliador(Protocol):
    def avaliar(self, pedido: PedidoVerificacao) -> ResultadoAnalise: ...


class ConfiguracaoIncompleta(Exception):
    pass


def criar_avaliador(settings: Settings) -> Avaliador:
    if settings.avaliador == "simulado":
        return AvaliadorSimulado()
    chave = settings.gemini_api_key.get_secret_value()
    if not chave:
        raise ConfiguracaoIncompleta(
            "Defina GEMINI_API_KEY no .env ou use AVALIADOR=simulado para testar sem modelo."
        )
    return AvaliadorGemini(chave, settings.modelo_avaliador)
