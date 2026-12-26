"""Painel com a evolução da taxa de alucinação.

uv run streamlit run src/sentinela/painel.py
"""

import altair as alt
import pandas as pd
import streamlit as st

from sentinela import banco, indicadores
from sentinela.config import settings

# Paleta validada para daltonismo. Cada modelo mantém a sua cor, mesmo com filtros.
CORES_CLARO = [
    "#257de0",
    "#f47230",
    "#00b894",
    "#f2a600",
    "#ee7fac",
    "#008a17",
    "#6a4ce2",
    "#ec4647",
]
CORES_ESCURO = [
    "#338ced",
    "#e76624",
    "#00a888",
    "#d28e05",
    "#e24d8b",
    "#0aac23",
    "#9887ef",
    "#eb6263",
]
MAXIMO_LINHAS = len(CORES_CLARO)


@st.cache_resource
def obter_pool() -> banco.Pool:
    pool = banco.abrir_pool(settings.database_url)
    banco.criar_tabelas(pool)
    return pool


def com_taxa(dados: pd.DataFrame, colunas: list[str]) -> pd.DataFrame:
    """Soma antes de dividir: a média das taxas daria o mesmo peso a dias desiguais."""
    soma = dados.groupby(colunas, as_index=False)[
        ["verificacoes", "afirmacoes", "com_problema", "custo_usd"]
    ].sum()
    soma["taxa"] = soma["com_problema"] / soma["afirmacoes"].where(soma["afirmacoes"] > 0)
    return soma


def grafico_por_dia(
    por_dia: pd.DataFrame, modelos: list[str], cores: list[str]
) -> alt.LayerChart | alt.FacetChart:
    base = alt.Chart(por_dia).encode(
        x=alt.X("yearmonthdate(dia):T", title=None, axis=alt.Axis(format="%d/%m", grid=False)),
        y=alt.Y("taxa:Q", title="Taxa de alucinação", axis=alt.Axis(format=".0%", tickCount=5)),
        color=alt.Color(
            "modelo:N",
            title="Modelo",
            scale=alt.Scale(domain=modelos, range=cores[: len(modelos)]),
            legend=alt.Legend(orient="top"),
        ),
        tooltip=[
            alt.Tooltip("dia:T", title="Dia", format="%d/%m/%Y"),
            alt.Tooltip("modelo:N", title="Modelo"),
            alt.Tooltip("taxa:Q", title="Taxa", format=".1%"),
            alt.Tooltip("com_problema:Q", title="Com problema"),
            alt.Tooltip("afirmacoes:Q", title="Afirmações"),
        ],
    )
    limite = (
        alt.Chart(pd.DataFrame({"limite": [settings.limite_taxa_alucinacao]}))
        .mark_rule(strokeDash=[5, 4], color="gray")
        .encode(y="limite:Q", tooltip=alt.Tooltip("limite:Q", title="Limite", format=".0%"))
    )
    return alt.layer(limite, base.mark_line(strokeWidth=2), base.mark_circle(size=80, opacity=1))


def grafico_por_versao(por_versao: pd.DataFrame, cor: str) -> alt.LayerChart | alt.FacetChart:
    dados = por_versao.assign(nome=por_versao["modelo"] + " · " + por_versao["versao_prompt"])
    base = alt.Chart(dados).encode(
        x=alt.X("taxa:Q", title="Taxa de alucinação", axis=alt.Axis(format=".0%", tickCount=5)),
        y=alt.Y("nome:N", title=None, sort="-x", axis=alt.Axis(labelLimit=260)),
        tooltip=[
            alt.Tooltip("modelo:N", title="Modelo"),
            alt.Tooltip("versao_prompt:N", title="Versão do prompt"),
            alt.Tooltip("taxa:Q", title="Taxa", format=".1%"),
            alt.Tooltip("com_problema:Q", title="Com problema"),
            alt.Tooltip("afirmacoes:Q", title="Afirmações"),
        ],
    )
    barras = base.mark_bar(size=18, cornerRadiusEnd=4, color=cor)
    rotulos = base.mark_text(align="left", dx=6, color="gray").encode(
        text=alt.Text("taxa:Q", format=".1%")
    )
    return alt.layer(barras, rotulos).properties(height=alt.Step(30))


def main() -> None:
    st.set_page_config(page_title="Sentinela", layout="wide")
    st.title("Sentinela")
    st.caption("Taxa de alucinação: parte das afirmações contraditas ou sem apoio nas fontes.")

    coluna_periodo, coluna_avaliador, coluna_modelos = st.columns([1, 1, 2])
    dias = coluna_periodo.selectbox(
        "Período", [7, 30, 90], index=1, format_func=lambda d: f"Últimos {d} dias"
    )
    pool = obter_pool()
    falhas = indicadores.contar_falhas(pool, dias)
    dados = pd.DataFrame(indicadores.taxas_por_dia(pool, dias))
    if dados.empty:
        st.info("Nenhuma análise concluída no período. Envie um pedido para POST /verificacoes.")
        if falhas:
            st.warning(f"{falhas} análises falharam no período.")
        return

    # Avaliadores diferentes erram de formas diferentes. Misturar as taxas enganaria.
    avaliador = coluna_avaliador.selectbox("Avaliador", sorted(dados["avaliador"].unique()))
    dados = dados[dados["avaliador"] == avaliador]
    modelos = sorted(dados["modelo"].unique())
    escolhidos = coluna_modelos.multiselect("Modelos", modelos, default=modelos)
    dados = dados[dados["modelo"].isin(escolhidos)]
    if dados.empty:
        st.info("Escolha ao menos um modelo.")
        return

    total = int(dados["afirmacoes"].sum())
    quadros = st.columns(4)
    quadros[0].metric(
        "Taxa de alucinação", f"{dados['com_problema'].sum() / total:.1%}" if total else "—"
    )
    quadros[1].metric("Afirmações conferidas", total)
    quadros[2].metric("Análises concluídas", int(dados["verificacoes"].sum()))
    quadros[3].metric("Custo da avaliação", f"US$ {dados['custo_usd'].sum():.4f}")
    if falhas:
        st.warning(f"{falhas} análises falharam no período e não entram na taxa.")

    escuro = st.context.theme.type == "dark"
    cores = CORES_ESCURO if escuro else CORES_CLARO

    st.subheader("Por dia e modelo")
    if len(modelos) > MAXIMO_LINHAS:
        st.caption(f"O gráfico mostra os {MAXIMO_LINHAS} primeiros modelos; veja todos na tabela.")
    por_dia = com_taxa(dados, ["dia", "modelo"])
    por_dia = por_dia[por_dia["modelo"].isin(modelos[:MAXIMO_LINHAS])]
    por_dia["dia"] = pd.to_datetime(por_dia["dia"])
    st.altair_chart(grafico_por_dia(por_dia, modelos[:MAXIMO_LINHAS], cores), width="stretch")
    st.caption(f"Linha tracejada: limite do alerta ({settings.limite_taxa_alucinacao:.0%}).")

    st.subheader("Por modelo e versão do prompt")
    por_versao = com_taxa(dados, ["modelo", "versao_prompt"])
    st.altair_chart(grafico_por_versao(por_versao, cores[0]), width="stretch")
    st.dataframe(
        por_versao[
            ["modelo", "versao_prompt", "verificacoes", "afirmacoes", "com_problema", "taxa"]
        ],
        hide_index=True,
        width="stretch",
        column_config={
            "modelo": "Modelo",
            "versao_prompt": "Versão do prompt",
            "verificacoes": "Análises",
            "afirmacoes": "Afirmações",
            "com_problema": "Com problema",
            "taxa": st.column_config.NumberColumn("Taxa", format="percent"),
        },
    )

    st.info(
        "**O avaliador também erra.** Ele pode acusar uma afirmação correta ou deixar passar uma "
        "inventada, e só conhece as fontes recebidas. Use a taxa para acompanhar tendências e "
        "comparar versões, e confira os casos importantes. Os acertos medidos estão no README."
    )


main()
