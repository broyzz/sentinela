import pytest

from sentinela.privacidade import ocultar_dados_pessoais


@pytest.mark.parametrize(
    ("original", "esperado"),
    [
        ("CPF 529.982.247-25.", "CPF [CPF]."),
        ("CPF 529982247-25", "CPF [CPF]"),
        ("CPF 52998224725", "CPF [CPF]"),
        ("CPF 529 982 247 25", "CPF [CPF]"),
        ("CPF digitado errado 529.982.247-99", "CPF digitado errado [CPF]"),
        ("fale com ana.souza+x@mail.exemplo.com.br.", "fale com [EMAIL]."),
    ],
)
def test_oculta_cpf_e_email(original: str, esperado: str) -> None:
    assert ocultar_dados_pessoais(original) == esperado


@pytest.mark.parametrize(
    "texto",
    [
        "telefone 11987654321",
        "protocolo 123456789012345",
        "valor R$ 1.234.567,89",
        "CNPJ 11.222.333/0001-81",
        "11111111111",
    ],
)
def test_preserva_outros_numeros(texto: str) -> None:
    assert ocultar_dados_pessoais(texto) == texto
