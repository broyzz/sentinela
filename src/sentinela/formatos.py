"""Formatos de entrada e saída da API."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from sentinela.privacidade import ocultar_dados_pessoais

LIMITE_TRECHOS = 20
LIMITE_CARACTERES = 10_000


def _sem_caractere_nulo(texto: str) -> str:
    if "\x00" in texto:
        raise ValueError("o texto não pode conter o caractere nulo")
    return texto


def _sem_dados_pessoais(texto: str) -> str:
    # Ocultar aqui faria dois identificadores diferentes virarem o mesmo. Por isso, recusa.
    if ocultar_dados_pessoais(texto) != texto:
        raise ValueError("identificadores não podem conter CPF nem e-mail")
    return texto


Identificador = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    AfterValidator(_sem_caractere_nulo),
    AfterValidator(_sem_dados_pessoais),
]
TextoProtegido = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=LIMITE_CARACTERES),
    AfterValidator(_sem_caractere_nulo),
    AfterValidator(ocultar_dados_pessoais),
]


class Situacao(StrEnum):
    PENDENTE = "pendente"
    CONCLUIDA = "concluida"
    FALHOU = "falhou"


class Classificacao(StrEnum):
    APOIADA = "apoiada"
    CONTRADITA = "contradita"
    SEM_APOIO = "sem_apoio"


class Trecho(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Identificador
    texto: TextoProtegido


class PedidoVerificacao(BaseModel):
    """Pedido já com CPF e e-mail ocultos: nenhum outro módulo vê o texto original."""

    model_config = ConfigDict(extra="forbid")

    id_externo: Identificador | None = None
    origem: Identificador
    modelo: Identificador
    versao_prompt: Identificador
    pergunta: TextoProtegido
    resposta: TextoProtegido
    trechos: list[Trecho] = Field(max_length=LIMITE_TRECHOS)

    @model_validator(mode="after")
    def _ids_de_trechos_unicos(self) -> "PedidoVerificacao":
        ids = [trecho.id for trecho in self.trechos]
        if len(ids) != len(set(ids)):
            raise ValueError("cada trecho precisa de um id diferente")
        return self


class VerificacaoRecebida(BaseModel):
    id: UUID


class Afirmacao(BaseModel):
    texto: str
    classificacao: Classificacao
    trecho_id: str | None = None
    justificativa: str = ""


class ResultadoAnalise(BaseModel):
    """O que o avaliador devolve e o banco guarda."""

    afirmacoes: list[Afirmacao]
    modelo_avaliador: str
    versao_prompt_avaliador: str
    tempo_ms: int = 0
    tokens_entrada: int = 0
    tokens_saida: int = 0
    custo_usd: float | None = None  # None quando o preço do modelo não foi configurado


class Verificacao(BaseModel):
    """Situação e resultado de uma análise."""

    id: UUID
    situacao: Situacao
    id_externo: str | None
    origem: str
    modelo: str
    versao_prompt: str
    criada_em: datetime
    concluida_em: datetime | None = None
    tentativas: int = 0
    motivo_falha: str | None = None
    afirmacoes: list[Afirmacao] = []
    modelo_avaliador: str | None = None
    versao_prompt_avaliador: str | None = None
    tempo_ms: int | None = None
    tokens_entrada: int | None = None
    tokens_saida: int | None = None
    custo_usd: float | None = None
