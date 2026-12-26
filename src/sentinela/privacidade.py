"""Oculta CPF e e-mail antes de gravar no banco ou enviar ao modelo."""

import re

CPF_OCULTO = "[CPF]"
EMAIL_OCULTO = "[EMAIL]"

_EMAIL = re.compile(r"[\w.+%-]+@[\w-]+(?:\.[\w-]+)+")
_ONZE_DIGITOS = re.compile(r"(?<!\d)\d{3}([.\s]?)\d{3}([.\s]?)\d{3}([-.\s]?)\d{2}(?!\d)")


def _cpf_valido(digitos: str) -> bool:
    """Confere os dois dígitos verificadores."""
    if len(set(digitos)) == 1:
        return False
    for tamanho in (9, 10):
        soma = sum(int(d) * (tamanho + 1 - i) for i, d in enumerate(digitos[:tamanho]))
        if soma * 10 % 11 % 10 != int(digitos[tamanho]):
            return False
    return True


def _ocultar_cpf(achado: re.Match[str]) -> str:
    # Com a pontuação típica, oculta mesmo que os dígitos não confiram (erro de digitação).
    # Sem ela, exige dígitos válidos para não apagar telefones e protocolos.
    pontuacao_tipica = achado[1] == "." or achado[3] == "-"
    digitos = re.sub(r"\D", "", achado[0])
    return CPF_OCULTO if pontuacao_tipica or _cpf_valido(digitos) else achado[0]


def ocultar_dados_pessoais(texto: str) -> str:
    return _ONZE_DIGITOS.sub(_ocultar_cpf, _EMAIL.sub(EMAIL_OCULTO, texto))
