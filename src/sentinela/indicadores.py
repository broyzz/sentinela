"""Taxa de alucinação: parte das afirmações que é `contradita` ou `sem_apoio`."""

import logging
from dataclasses import dataclass
from datetime import date

from sentinela import banco
from sentinela.config import Settings

log = logging.getLogger(__name__)

FUSO = "America/Sao_Paulo"  # define onde um dia termina e outro começa


@dataclass
class TaxaDoDia:
    dia: date
    modelo: str
    versao_prompt: str
    avaliador: str
    verificacoes: int
    afirmacoes: int
    com_problema: int
    custo_usd: float


def taxas_por_dia(pool: banco.Pool, dias: int) -> list[TaxaDoDia]:
    """Só análises concluídas, agrupadas pelo dia em que o pedido chegou."""
    with pool.connection() as conexao:
        linhas = conexao.execute(
            """WITH contagem AS (
                   SELECT v.id, v.criada_em, v.modelo, v.versao_prompt, v.modelo_avaliador,
                          v.custo_usd, count(a.ordem) AS afirmacoes,
                          count(a.ordem) FILTER (WHERE a.classificacao <> 'apoiada') AS com_problema
                   FROM verificacoes v LEFT JOIN afirmacoes a ON a.verificacao_id = v.id
                   WHERE v.situacao = 'concluida'
                     AND (v.criada_em AT TIME ZONE %(fuso)s)::date
                         > (now() AT TIME ZONE %(fuso)s)::date - %(dias)s::integer
                   GROUP BY v.id
               )
               SELECT (criada_em AT TIME ZONE %(fuso)s)::date AS dia, modelo, versao_prompt,
                      modelo_avaliador AS avaliador, count(*) AS verificacoes,
                      sum(afirmacoes)::integer AS afirmacoes,
                      sum(com_problema)::integer AS com_problema,
                      coalesce(sum(custo_usd), 0) AS custo_usd
               FROM contagem GROUP BY 1, 2, 3, 4 ORDER BY 1, 2, 3, 4""",
            {"fuso": FUSO, "dias": dias},
        ).fetchall()
    return [TaxaDoDia(**linha) for linha in linhas]


def contar_falhas(pool: banco.Pool, dias: int) -> int:
    with pool.connection() as conexao:
        linha = conexao.execute(
            """SELECT count(*) AS total FROM verificacoes
               WHERE situacao = 'falhou'
                 AND (criada_em AT TIME ZONE %(fuso)s)::date
                     > (now() AT TIME ZONE %(fuso)s)::date - %(dias)s::integer""",
            {"fuso": FUSO, "dias": dias},
        ).fetchone()
    assert linha is not None
    return int(linha["total"])


def alertar_se_passar_do_limite(
    pool: banco.Pool, settings: Settings, modelo: str, versao_prompt: str
) -> bool:
    """Avisa no log quando a taxa recente do modelo e da versão do prompt passa do limite."""
    with pool.connection() as conexao:
        linha = conexao.execute(
            """SELECT count(*) AS total,
                      count(*) FILTER (WHERE a.classificacao <> 'apoiada') AS com_problema
               FROM verificacoes v JOIN afirmacoes a ON a.verificacao_id = v.id
               WHERE v.situacao = 'concluida' AND v.modelo = %s AND v.versao_prompt = %s
                 AND v.concluida_em > now() - make_interval(hours => %s)""",
            (modelo, versao_prompt, settings.alerta_janela_horas),
        ).fetchone()
    assert linha is not None
    total, com_problema = linha["total"], linha["com_problema"]
    # Com poucas afirmações, um único erro já daria uma taxa alta.
    if total < settings.alerta_minimo_afirmacoes:
        return False
    taxa = com_problema / total
    if taxa <= settings.limite_taxa_alucinacao:
        return False
    log.warning(
        "ALERTA: taxa de alucinação de %.1f%% passou do limite de %.1f%% "
        "(modelo=%s, versao_prompt=%s, %d de %d afirmações nas últimas %d h)",
        taxa * 100,
        settings.limite_taxa_alucinacao * 100,
        modelo,
        versao_prompt,
        com_problema,
        total,
        settings.alerta_janela_horas,
    )
    return True
