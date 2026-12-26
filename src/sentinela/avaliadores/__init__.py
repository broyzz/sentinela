"""Avaliadores que separam a resposta em afirmações e classificam cada uma."""

from typing import Protocol

from sentinela.avaliadores.simulado import AvaliadorSimulado
from sentinela.formatos import PedidoVerificacao, ResultadoAnalise


class Avaliador(Protocol):
    def avaliar(self, pedido: PedidoVerificacao) -> ResultadoAnalise: ...


def criar_avaliador(nome: str) -> Avaliador:
    if nome == "simulado":
        return AvaliadorSimulado()
    raise ValueError(f"Avaliador desconhecido: {nome!r}. Use 'simulado'.")
