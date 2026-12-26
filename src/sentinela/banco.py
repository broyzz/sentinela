"""Gravação e consulta no PostgreSQL."""

from importlib.resources import files
from typing import Any
from uuid import UUID

from psycopg import Connection
from psycopg.rows import DictRow, dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

from sentinela.formatos import (
    Afirmacao,
    PedidoVerificacao,
    ResultadoAnalise,
    Situacao,
    Verificacao,
)

Pool = ConnectionPool[Connection[DictRow]]

_COLUNAS = """id, situacao, id_externo, origem, modelo, versao_prompt, criada_em, concluida_em,
    tentativas, motivo_falha, modelo_avaliador, versao_prompt_avaliador, tempo_ms,
    tokens_entrada, tokens_saida, custo_usd"""
_TRAVA_DO_ESQUEMA = 5443  # número qualquer, igual em todos os processos


def abrir_pool(url: str) -> Pool:
    pool: Pool = ConnectionPool(
        url,
        connection_class=Connection[DictRow],
        kwargs={"row_factory": dict_row},
        min_size=1,
        max_size=10,
        timeout=10,
        check=ConnectionPool.check_connection,
        open=False,
    )
    try:
        pool.open(wait=True, timeout=10)
    except Exception:
        pool.close()
        raise
    return pool


def criar_tabelas(pool: Pool) -> None:
    esquema = files("sentinela").joinpath("esquema.sql").read_bytes()
    with pool.connection() as conexao:
        # A API e o trabalhador podem iniciar juntos: a trava evita que criem ao mesmo tempo.
        conexao.execute("SELECT pg_advisory_xact_lock(%s)", (_TRAVA_DO_ESQUEMA,))
        conexao.execute(esquema)


def registrar_pedido(pool: Pool, pedido: PedidoVerificacao) -> tuple[UUID, bool]:
    """Devolve o id e se o pedido é novo. Repetir origem e id_externo devolve o id existente."""
    with pool.connection() as conexao:
        # O DO UPDATE não muda nada: existe para o RETURNING trazer também a linha já gravada.
        # xmax = 0 indica que a linha acabou de ser inserida.
        linha = conexao.execute(
            """INSERT INTO verificacoes
                   (id_externo, origem, modelo, versao_prompt, pergunta, resposta, trechos)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (origem, id_externo) DO UPDATE SET id_externo = EXCLUDED.id_externo
               RETURNING id, xmax = 0 AS nova""",
            (
                pedido.id_externo,
                pedido.origem,
                pedido.modelo,
                pedido.versao_prompt,
                pedido.pergunta,
                pedido.resposta,
                Jsonb([trecho.model_dump() for trecho in pedido.trechos]),
            ),
        ).fetchone()
    assert linha is not None
    return linha["id"], linha["nova"]


def carregar_pendente(pool: Pool, id: UUID) -> PedidoVerificacao | None:
    """Devolve o pedido a analisar, ou None se ele não existe ou já terminou."""
    with pool.connection() as conexao:
        linha = conexao.execute(
            """SELECT id_externo, origem, modelo, versao_prompt, pergunta, resposta, trechos
               FROM verificacoes WHERE id = %s AND situacao = 'pendente'""",
            (id,),
        ).fetchone()
    return PedidoVerificacao.model_validate(linha) if linha else None


def concluir(pool: Pool, id: UUID, resultado: ResultadoAnalise) -> bool:
    """Grava o resultado uma única vez. Devolve False se a análise já tinha terminado."""
    with pool.connection() as conexao:
        alterada = conexao.execute(
            """UPDATE verificacoes
               SET situacao = 'concluida', concluida_em = now(), tentativas = tentativas + 1,
                   motivo_falha = NULL, modelo_avaliador = %s, versao_prompt_avaliador = %s,
                   tempo_ms = %s, tokens_entrada = %s, tokens_saida = %s, custo_usd = %s
               WHERE id = %s AND situacao = 'pendente'""",
            (
                resultado.modelo_avaliador,
                resultado.versao_prompt_avaliador,
                resultado.tempo_ms,
                resultado.tokens_entrada,
                resultado.tokens_saida,
                resultado.custo_usd,
                id,
            ),
        )
        if alterada.rowcount == 0:
            return False
        with conexao.cursor() as cursor:
            cursor.executemany(
                """INSERT INTO afirmacoes
                       (verificacao_id, ordem, texto, classificacao, trecho_id, justificativa)
                   VALUES (%s, %s, %s, %s, %s, %s)""",
                [
                    (id, ordem, a.texto, a.classificacao, a.trecho_id, a.justificativa)
                    for ordem, a in enumerate(resultado.afirmacoes)
                ],
            )
    return True


def registrar_falha(pool: Pool, id: UUID, motivo: str, maximo_tentativas: int) -> Situacao:
    """Conta a tentativa. Ao chegar ao máximo, a situação vira `falhou`."""
    with pool.connection() as conexao:
        linha = conexao.execute(
            """UPDATE verificacoes
               SET tentativas = tentativas + 1, motivo_falha = %(motivo)s,
                   situacao = CASE WHEN tentativas + 1 >= %(maximo)s THEN 'falhou'
                                   ELSE 'pendente' END,
                   concluida_em = CASE WHEN tentativas + 1 >= %(maximo)s THEN now() END
               WHERE id = %(id)s AND situacao = 'pendente'
               RETURNING situacao""",
            {"motivo": motivo, "maximo": maximo_tentativas, "id": id},
        ).fetchone()
    # Sem linha pendente, outra execução já terminou esta análise: não há o que repetir.
    return Situacao(linha["situacao"]) if linha else Situacao.CONCLUIDA


def remover_pendente(pool: Pool, id: UUID) -> None:
    with pool.connection() as conexao:
        conexao.execute("DELETE FROM verificacoes WHERE id = %s AND situacao = 'pendente'", (id,))


def buscar(pool: Pool, id: UUID) -> Verificacao | None:
    encontradas = _consultar(pool, "id = %(id)s", {"id": id})
    return encontradas[0] if encontradas else None


def listar(
    pool: Pool, modelo: str | None = None, versao_prompt: str | None = None, limite: int = 50
) -> list[Verificacao]:
    """Mais recentes primeiro."""
    return _consultar(
        pool,
        """(%(modelo)s::text IS NULL OR modelo = %(modelo)s)
           AND (%(versao_prompt)s::text IS NULL OR versao_prompt = %(versao_prompt)s)""",
        {"modelo": modelo, "versao_prompt": versao_prompt},
        limite,
    )


def _consultar(
    pool: Pool, condicao: str, valores: dict[str, Any], limite: int = 1
) -> list[Verificacao]:
    # `condicao` é sempre um texto fixo deste módulo; os valores do usuário vão em `valores`.
    consulta = f"""SELECT {_COLUNAS} FROM verificacoes WHERE {condicao}
                   ORDER BY criada_em DESC, id LIMIT %(limite)s"""
    with pool.connection() as conexao:
        linhas = conexao.execute(consulta.encode(), valores | {"limite": limite}).fetchall()
        afirmacoes = conexao.execute(
            "SELECT * FROM afirmacoes WHERE verificacao_id = ANY(%s) ORDER BY ordem",
            ([linha["id"] for linha in linhas],),
        ).fetchall()
    por_verificacao: dict[UUID, list[Afirmacao]] = {}
    for afirmacao in afirmacoes:
        por_verificacao.setdefault(afirmacao["verificacao_id"], []).append(
            Afirmacao.model_validate(afirmacao)
        )
    return [
        Verificacao(**linha, afirmacoes=por_verificacao.get(linha["id"], [])) for linha in linhas
    ]
