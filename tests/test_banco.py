from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from dados_de_teste import pedido_validado, resultado

from sentinela import banco
from sentinela.formatos import Classificacao, Situacao

C = Classificacao


def test_grava_e_busca_o_pedido(pool: banco.Pool) -> None:
    pedido = pedido_validado(id_externo="a1")
    id, nova = banco.registrar_pedido(pool, pedido)
    assert nova
    assert banco.carregar_pendente(pool, id) == pedido
    gravada = banco.buscar(pool, id)
    assert gravada is not None
    assert (gravada.situacao, gravada.afirmacoes) == (Situacao.PENDENTE, [])


def test_id_inexistente(pool: banco.Pool) -> None:
    assert banco.buscar(pool, uuid4()) is None
    assert banco.carregar_pendente(pool, uuid4()) is None


def test_mesmo_id_externo_devolve_o_mesmo_id_mesmo_ao_mesmo_tempo(pool: banco.Pool) -> None:
    pedido = pedido_validado(id_externo="repetido")
    with ThreadPoolExecutor(8) as executor:
        recebidos = list(executor.map(lambda _: banco.registrar_pedido(pool, pedido), range(20)))
    assert len({id for id, _ in recebidos}) == 1
    assert sum(nova for _, nova in recebidos) == 1


def test_id_externo_so_se_repete_dentro_da_mesma_origem(pool: banco.Pool) -> None:
    a, _ = banco.registrar_pedido(pool, pedido_validado(id_externo="1", origem="sistema-a"))
    b, _ = banco.registrar_pedido(pool, pedido_validado(id_externo="1", origem="sistema-b"))
    assert a != b


def test_sem_id_externo_cada_pedido_e_novo(pool: banco.Pool) -> None:
    pedido = pedido_validado()
    assert banco.registrar_pedido(pool, pedido)[0] != banco.registrar_pedido(pool, pedido)[0]


def test_conclui_uma_unica_vez_com_todos_os_dados(pool: banco.Pool) -> None:
    id, _ = banco.registrar_pedido(pool, pedido_validado())
    assert banco.concluir(pool, id, resultado(C.APOIADA, C.CONTRADITA))
    assert not banco.concluir(pool, id, resultado(C.SEM_APOIO))

    gravada = banco.buscar(pool, id)
    assert gravada is not None
    assert gravada.situacao == Situacao.CONCLUIDA
    assert [a.classificacao for a in gravada.afirmacoes] == [C.APOIADA, C.CONTRADITA]
    assert (gravada.modelo, gravada.versao_prompt) == ("modelo-a", "v1")
    assert (gravada.tempo_ms, gravada.custo_usd) == (12, 0.001)
    assert banco.carregar_pendente(pool, id) is None


def test_terceira_falha_encerra_e_guarda_o_motivo(pool: banco.Pool) -> None:
    id, _ = banco.registrar_pedido(pool, pedido_validado())
    situacoes = [banco.registrar_falha(pool, id, f"erro {i}", 3) for i in (1, 2, 3)]
    assert situacoes == [Situacao.PENDENTE, Situacao.PENDENTE, Situacao.FALHOU]
    gravada = banco.buscar(pool, id)
    assert gravada is not None
    assert (gravada.motivo_falha, gravada.tentativas) == ("erro 3", 3)


def test_filtra_por_modelo_e_versao_do_prompt(pool: banco.Pool) -> None:
    for modelo, versao in [("a", "v1"), ("a", "v2"), ("b", "v1")]:
        id, _ = banco.registrar_pedido(pool, pedido_validado(modelo=modelo, versao_prompt=versao))
        banco.concluir(pool, id, resultado(C.APOIADA))
    assert len(banco.listar(pool)) == 3
    assert len(banco.listar(pool, modelo="a")) == 2
    (unica,) = banco.listar(pool, modelo="a", versao_prompt="v2")
    assert (unica.modelo, unica.versao_prompt, len(unica.afirmacoes)) == ("a", "v2", 1)


def test_banco_nao_guarda_cpf_nem_email(pool: banco.Pool) -> None:
    texto = "CPF 529.982.247-25 e ana@exemplo.com"
    banco.registrar_pedido(
        pool,
        pedido_validado(pergunta=texto, resposta=texto, trechos=[{"id": "a", "texto": texto}]),
    )
    with pool.connection() as conexao:
        linha = conexao.execute("SELECT v::text AS tudo FROM verificacoes v").fetchone()
    assert linha is not None
    assert "529" not in linha["tudo"] and "@" not in linha["tudo"]
