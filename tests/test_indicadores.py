import logging
from datetime import timedelta

import pytest
from dados_de_teste import pedido_validado, resultado

from sentinela import analise, banco, indicadores
from sentinela.config import Settings
from sentinela.formatos import Classificacao, PedidoVerificacao, ResultadoAnalise

A, X, S = Classificacao.APOIADA, Classificacao.CONTRADITA, Classificacao.SEM_APOIO


def analisada(
    pool: banco.Pool, modelo: str, versao: str, *classificacoes: Classificacao, dias_atras: int = 0
) -> None:
    id, _ = banco.registrar_pedido(pool, pedido_validado(modelo=modelo, versao_prompt=versao))
    banco.concluir(pool, id, resultado(*classificacoes))
    with pool.connection() as conexao:
        conexao.execute(
            """UPDATE verificacoes SET criada_em = criada_em - %(t)s,
               concluida_em = concluida_em - %(t)s WHERE id = %(id)s""",
            {"t": timedelta(days=dias_atras), "id": id},
        )


def test_taxa_por_dia_modelo_e_versao(pool: banco.Pool) -> None:
    analisada(pool, "a", "v1", A, A, A, X)
    analisada(pool, "a", "v1", A, A, S, X)
    analisada(pool, "a", "v2", A)
    analisada(pool, "b", "v1", X, dias_atras=2)
    analisada(pool, "b", "v1", X, dias_atras=40)
    analisada(pool, "c", "v1")
    linhas = indicadores.taxas_por_dia(pool, dias=30)
    assert [
        (t.modelo, t.versao_prompt, t.verificacoes, t.afirmacoes, t.com_problema) for t in linhas
    ] == [("b", "v1", 1, 1, 1), ("a", "v1", 2, 8, 3), ("a", "v2", 1, 1, 0), ("c", "v1", 1, 0, 0)]
    assert linhas[0].dia < linhas[1].dia
    assert linhas[1].custo_usd == pytest.approx(0.002)


class AvaliadorFixo:
    def __init__(self, *classificacoes: Classificacao) -> None:
        self.classificacoes = classificacoes

    def avaliar(self, pedido: PedidoVerificacao) -> ResultadoAnalise:
        saida = resultado(*self.classificacoes)
        for afirmacao in saida.afirmacoes:
            afirmacao.trecho_id = pedido.trechos[0].id
        return saida


def analisar(pool: banco.Pool, *classificacoes: Classificacao) -> None:
    id, _ = banco.registrar_pedido(pool, pedido_validado(modelo="a", versao_prompt="v1"))
    analise.executar(pool, lambda: AvaliadorFixo(*classificacoes), id)


def test_alerta_no_log_quando_passa_do_limite(
    pool: banco.Pool, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="sentinela.indicadores"):
        analisar(pool, *[A] * 6, *[X] * 3)
        assert caplog.records == []  # 9 afirmações: abaixo do mínimo de 10
        analisar(pool, A)
    (aviso,) = caplog.records
    assert aviso.levelname == "WARNING"
    assert "30.0% passou do limite de 20.0%" in aviso.getMessage()
    assert "modelo=a, versao_prompt=v1" in aviso.getMessage()


def test_sem_alerta_no_limite_ou_fora_da_janela(
    pool: banco.Pool, caplog: pytest.LogCaptureFixture
) -> None:
    analisada(pool, "a", "v1", *[X] * 20, dias_atras=2)
    analisar(pool, *[A] * 8, *[S] * 2)
    assert "ALERTA" not in caplog.text


def test_erro_no_alerta_nao_repete_a_analise(
    pool: banco.Pool, monkeypatch: pytest.MonkeyPatch
) -> None:
    def quebrar(*_: object) -> bool:
        raise RuntimeError("banco caiu")

    monkeypatch.setattr(indicadores, "alertar_se_passar_do_limite", quebrar)
    analisar(pool, A)
    assert banco.listar(pool)[0].situacao == "concluida"


def test_limite_invalido_e_recusado() -> None:
    with pytest.raises(ValueError):
        Settings(limite_taxa_alucinacao=20)
