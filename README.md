# Sentinela

[![CI](https://github.com/broyzz/sentinela/actions/workflows/ci.yml/badge.svg)](https://github.com/broyzz/sentinela/actions/workflows/ci.yml)
[![Python 3.13+](https://img.shields.io/badge/python-3.13+-blue.svg)](pyproject.toml)
[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-green.svg)](LICENSE)

Confere se cada afirmação de uma resposta de IA tem apoio nas fontes, registra o resultado e mostra a
evolução da taxa de alucinação.

> **In English:** hallucination monitoring for AI answers. Each claim in an answer is checked against its sources
> and labeled as supported, contradicted or unsupported. FastAPI receives the request, a Dramatiq worker analyzes
> it in the background, and a Streamlit dashboard shows the hallucination rate per model and prompt version. A
> quality gate in CI fails the build when the detector gets worse.

## O problema

Empresas colocam IA em produção e só descobrem respostas inventadas quando o cliente reclama. O Sentinela
recebe a pergunta, a resposta e os trechos usados como fonte. Em segundo plano, separa a resposta em
afirmações e classifica cada uma:

| Classificação | Significado | Exemplo, com a fonte "prazo de 7 dias" |
|---|---|---|
| `apoiada` | A fonte diz o mesmo | "O prazo é de uma semana" |
| `contradita` | A fonte diz algo incompatível | "O prazo é de 30 dias" |
| `sem_apoio` | A fonte não trata do assunto | "O frete é grátis" |

![Painel com a taxa de alucinação por dia de dois modelos fictícios](docs/painel.png)

*Captura real do painel, em 2026-12-26, com dados fictícios e o avaliador simulado. As taxas ilustram a
tela e não são resultados de nenhum modelo. Para ver igual: `uv run python exemplos/sem_docker.py --historico`.*

## Situação

| Parte | Como foi verificada |
|---|---|
| API, fila, banco, painel e alerta | Executados de verdade, com o avaliador simulado |
| PostgreSQL e Redis do `docker-compose.yml` | Testados no Docker Desktop (Windows) e no GitHub Actions |
| Langfuse | Testado no GitHub Actions contra um Langfuse real, com leitura das etapas e da nota |
| Avaliador com Gemini | Executado de verdade em 2026-12-27, nas 60 afirmações do conjunto |
| Comparação com o DeepEval | **Só com respostas HTTP simuladas.** Falta medir com o Gemini real |

## Como rodar

O passo a passo, com exemplos e resultados esperados, está em [docs/como-testar.md](docs/como-testar.md).

### Sem Docker e sem chave

Requisito: [uv](https://docs.astral.sh/uv/). Um só comando sobe a API, o trabalhador e o painel:

```powershell
uv run python exemplos/sem_docker.py --historico
```

Usa um PostgreSQL embutido, um Redis simulado e o avaliador simulado. O painel fica em
http://127.0.0.1:8501. Em outro terminal, envie 36 pedidos fictícios e veja o painel e o alerta mudarem:

```powershell
uv run python exemplos/demonstracao.py
```

### Com Docker

Requisitos: uv e Docker.

```powershell
uv sync
Copy-Item .env.example .env          # preencha GEMINI_API_KEY ou use AVALIADOR=simulado
docker compose up -d --wait
```

Depois, um terminal para cada processo:

```powershell
uv run fastapi dev src/sentinela/main.py --port 8003
```

```powershell
uv run dramatiq sentinela.fila --processes 1 --threads 4
```

```powershell
uv run streamlit run src/sentinela/painel.py
```

A documentação interativa da API fica em http://127.0.0.1:8003/docs.

## Arquitetura

```mermaid
flowchart LR
    cliente[Sistema com IA] -->|POST /verificacoes| api[API FastAPI]
    api -->|1. grava como pendente| pg[(PostgreSQL)]
    api -->|2. põe na fila| redis[(Redis)]
    redis --> trabalhador[Trabalhador Dramatiq]
    trabalhador -->|separa e classifica| modelo[Gemini ou simulado]
    trabalhador -->|grava o resultado| pg
    trabalhador -.->|etapas e nota, opcional| langfuse[Langfuse]
    trabalhador -->|taxa acima do limite| log[Aviso no log]
    pg --> painel[Painel Streamlit]
    cliente -->|GET /verificacoes/id| api
```

1. A API valida o pedido, oculta CPF e e-mail, grava e responde 202 na hora.
2. O trabalhador chama o avaliador. Se falhar, tenta de novo, até 3 vezes.
3. Regras fixas corrigem o modelo: apoio ou contradição sem um trecho existente vira `sem_apoio`.
4. O resultado é gravado uma única vez, com modelo, versão do prompt, tempo e custo.

## Decisões principais

- **Duplicidade resolvida no banco**, com restrição de unicidade por origem e `id_externo`. Vale mesmo com
  pedidos simultâneos.
- **Dramatiq como fila**: novas tentativas prontas e funciona no Windows.
- **Dados pessoais ocultos na entrada**, antes de qualquer gravação ou envio.
- **Texto analisado separado das instruções**, para reduzir o risco de ele comandar o avaliador.
- **Langfuse opcional e local.** Fora do ar, a análise continua.

Os motivos e as alternativas descartadas estão em [docs/decisoes.md](docs/decisoes.md).
A conferência de cada critério está em [docs/criterios-de-aceite.md](docs/criterios-de-aceite.md).

## Resultados

Conjunto com 60 afirmações fictícias, 20 de cada tipo, criadas por IA e **sem revisão humana**
([avaliacao/conjunto.json](avaliacao/conjunto.json)). "Problema" é tudo o que for `contradita` ou
`sem_apoio`.

| Avaliador | Data | Precisão | Cobertura | Acerto por tipo | Tempo médio | Custo médio |
|---|---|---|---|---|---|---|
| Simulado (`regras-v1`) | 2026-12-26 | 68,0% | 85,0% | 50,0% | menos de 1 ms | US$ 0 |
| **Gemini** (`gemini-3.5-flash-lite`) | 2026-12-27 | **100,0%** | **100,0%** | **100,0%** | 1.512 ms | US$ 0,00039 |
| DeepEval com Gemini | ainda não medido | — | — | — | — | — |
| *Meta da spec* | | *80%* | *80%* | | | |

O Gemini passou da meta, mas o conjunto é pequeno, fácil e foi medido uma única vez: **100% aqui não quer dizer
que ele não erra**. O custo é o preço da camada paga; a medição usou a gratuita.

O avaliador simulado compara palavras e **não atinge a meta de precisão**. Acusar tudo como problema já
daria 66,7% de precisão neste conjunto. Ele existe para testar o sistema sem custo, não para uso real.

Para medir o Gemini e gravar o resultado:

```powershell
uv run python -m sentinela.medicao --avaliador gemini --salvar
```

A medição respeita os limites do nível gratuito e, se parar no meio, continua de onde parou quando o
comando é repetido.

## Limitações

- O avaliador também erra. A taxa serve para acompanhar tendências, não como prova sobre um caso.
- A conferência usa só os trechos recebidos. Se a fonte estiver errada, a resposta errada sai `apoiada`.
- O conjunto de medição é pequeno, fictício e sem revisão humana.
- Dois CPFs diferentes viram o mesmo `[CPF]`, então uma troca entre eles não é percebida. Nomes, telefones
  e endereços não são ocultos.
- Um texto malicioso ainda pode influenciar o avaliador. A separação reduz o risco, mas não o elimina.
- No nível gratuito do Gemini, o Google pode usar os dados enviados. Com dados de clientes, use o pago.
- A API não tem login e deve ficar em rede local.
- Se a API cair no instante entre gravar e enfileirar, o registro fica `pendente`.

## Conceitos e onde aparecem

| Conceito | Arquivo |
|---|---|
| Validação de entrada e limites | [formatos.py](src/sentinela/formatos.py) |
| Ocultação de dados pessoais | [privacidade.py](src/sentinela/privacidade.py) |
| API assíncrona do ponto de vista do cliente (202 + consulta) | [main.py](src/sentinela/main.py) |
| Fila, novas tentativas e espera crescente | [fila.py](src/sentinela/fila.py) |
| Idempotência e gravação única | [banco.py](src/sentinela/banco.py), [esquema.sql](src/sentinela/esquema.sql) |
| Orquestração da análise e regras após o modelo | [analise.py](src/sentinela/analise.py) |
| LLM como avaliador, saída estruturada e custo | [gemini.py](src/sentinela/avaliadores/gemini.py) |
| Proteção contra instruções no texto | [gemini.py](src/sentinela/avaliadores/gemini.py) |
| Avaliador trocável por configuração | [avaliadores/\_\_init\_\_.py](src/sentinela/avaliadores/__init__.py) |
| Avaliador simulado para testes | [simulado.py](src/sentinela/avaliadores/simulado.py) |
| Conjunto rotulado, precisão e cobertura | [medicao.py](src/sentinela/medicao.py), [conjunto.json](avaliacao/conjunto.json) |
| Comparação com biblioteca de mercado | [comparar_deepeval.py](avaliacao/comparar_deepeval.py) |
| Limites de uso, espera e retomada da medição | [medicao.py](src/sentinela/medicao.py) |
| Rastreamento com Langfuse e OpenTelemetry | [rastreamento.py](src/sentinela/rastreamento.py) |
| Indicadores e alerta | [indicadores.py](src/sentinela/indicadores.py) |
| Painel | [painel.py](src/sentinela/painel.py) |
| Trava de qualidade no CI | [ci.yml](.github/workflows/ci.yml), [detector.yml](.github/workflows/detector.yml) |
| Testes de integração com serviços reais | [conftest.py](tests/conftest.py), [langfuse.yml](.github/workflows/langfuse.yml) |

## Qualidade

```powershell
uv run pytest
uv run ruff check .
uv run mypy
```

Os testes não precisam de Docker nem de chave: usam um PostgreSQL embutido, um Redis simulado e o avaliador
simulado. Um teste é pulado na sua máquina porque exige um Langfuse real. Ele roda no GitHub Actions, em
[langfuse.yml](.github/workflows/langfuse.yml).

## Licença

[MIT](LICENSE).
