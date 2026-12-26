# Como testar

Comandos para o PowerShell, na pasta do projeto.

## Caminho rápido: sem Docker e sem chave

Você só precisa do [uv](https://docs.astral.sh/uv/). As portas 8003 e 8501 devem estar livres.

```powershell
uv run python exemplos/sem_docker.py --historico
```

Esperado: os endereços da API e do painel. Em http://127.0.0.1:8501, o painel mostra 14 dias de dois modelos
fictícios. Sem `--historico`, ele começa vazio.

Com esse terminal aberto, siga os passos 3, 4 e 5 em outro. As mensagens do trabalhador, como o `ALERTA`,
aparecem no primeiro. Pule os testes do passo 4 que param o trabalhador ou o Redis: aqui eles não são
separados. Encerre com `Ctrl+C`.

Os dados ficam em `.dados-locais/`. Para recomeçar do zero, encerre e apague essa pasta. Se houver uma
`GEMINI_API_KEY` no `.env`, os pedidos usam o avaliador do `.env`; o histórico é sempre do simulado.

## 1. Preparar

Você precisa do [uv](https://docs.astral.sh/uv/) e do Docker Desktop em execução.

```powershell
uv sync
```

```powershell
Copy-Item .env.example .env
```

Abra o `.env` e escolha o avaliador:

- **Sem chave:** `AVALIADOR=simulado`. Não custa nada, mas só compara palavras.
- **Com o Gemini:** `AVALIADOR=gemini` e preencha `GEMINI_API_KEY`. Crie a chave em
  https://aistudio.google.com/apikey.

```powershell
docker compose up -d --wait
```

Esperado: `postgres` e `redis` com a situação `Healthy`.

## 2. Subir o sistema

Use um terminal para cada comando e deixe os três abertos.

```powershell
uv run fastapi dev src/sentinela/main.py --port 8003
```

```powershell
uv run dramatiq sentinela.fila --processes 1 --threads 4
```

```powershell
uv run streamlit run src/sentinela/painel.py
```

Mudou o `.env`? Reinicie os três.

## 3. Enviar uma resposta com erro

A fonte diz 7 dias e a resposta diz 30. O texto também traz um CPF fictício.

```powershell
$v = Invoke-RestMethod -Method Post http://127.0.0.1:8003/verificacoes -ContentType "application/json" -InFile exemplos/contradita.json; $v
```

Esperado: um `id`, na hora. Espere alguns segundos e consulte:

```powershell
Invoke-RestMethod "http://127.0.0.1:8003/verificacoes/$($v.id)" | ConvertTo-Json -Depth 5
```

Esperado com o simulado:

- `situacao`: `concluida`
- "O consumidor tem prazo de 30 dias.": `contradita`, com `trecho_id` igual a `politica-1`
- "Meu CPF é [CPF].": `sem_apoio`, com o CPF oculto

Com o Gemini, o texto e a quantidade de afirmações podem variar, mas a do prazo deve ser `contradita`.

## 4. Conferir os outros comportamentos

| O que tentar | Resultado esperado |
|---|---|
| Repetir o envio do passo 3 | O mesmo `id`, sem nova análise no log do trabalhador |
| Enviar `exemplos/sem_trechos.json` | Todas as afirmações `sem_apoio` |
| Abrir `http://127.0.0.1:8003/verificacoes?modelo=modelo-de-teste&versao_prompt=v1` | Só as análises desse modelo e versão |
| Parar o trabalhador, enviar um pedido e consultar | `pendente`. Ao religar o trabalhador, vira `concluida` |
| Usar `AVALIADOR=gemini` sem chave e enviar um pedido com outro `id_externo` | Após 3 tentativas, `falhou`, com o motivo explicando a chave ausente |
| `docker compose stop redis` e enviar um pedido com outro `id_externo` | Erro 503 em cerca de 2 s. Volte com `docker compose start redis` |

## 5. Painel e alerta

```powershell
uv run python exemplos/demonstracao.py
```

Com `AVALIADOR=gemini`, este comando faz 36 chamadas ao modelo.

Esperado com o simulado:

- No painel (http://localhost:8501): `demo-a · v1` com 25%, `demo-a · v2` com 8,3% e `demo-b · v1` com 50%.
- No terminal do trabalhador: linhas com `ALERTA: taxa de alucinação de 50.0% passou do limite de 20.0%`.

O limite, a janela e o mínimo de afirmações ficam no `.env`.

## 6. Testes automáticos

Não precisam de Docker nem de chave.

```powershell
uv run pytest
```

Esperado: todos passam e 1 é pulado. O pulado, `test_langfuse_real_recebe_etapas_e_nota`, exige um Langfuse
real e roda no GitHub Actions, no fluxo "Langfuse real".

A comparação com o DeepEval tem testes próprios, porque a biblioteca é opcional. O primeiro uso baixa
dezenas de pacotes:

```powershell
uv run --group comparacao pytest avaliacao
```

```powershell
uv run python -m sentinela.medicao --avaliador simulado --conferir
```

Esperado: precisão de 68,0%, cobertura de 85,0% e `APROVADO`.

Para ver a trava reprovar, mude `COBERTURA_MINIMA` de `0.6` para `0.95` em
`src/sentinela/avaliadores/simulado.py` e repita o comando. Esperado: `REPROVADO`. Depois, desfaça.

## 7. Medir com o Gemini real

Precisa da chave no `.env`. São 60 chamadas, com pausa de 6 s entre elas: ao menos 6 minutos.

```powershell
uv run python -m sentinela.medicao --avaliador gemini --salvar
```

Comparação com o DeepEval, com cerca de 180 chamadas e ao menos 18 minutos:

```powershell
uv run --group comparacao python avaliacao/comparar_deepeval.py
```

Os resultados vão para `avaliacao/resultados/`, e o comando mostra a linha pronta para a tabela do README. A
meta é 80% de precisão e de cobertura.

Se algo der errado:

| Situação | O que acontece |
|---|---|
| Limite por minuto (429) ou falha passageira | Espera o tempo pedido pelo Google e tenta de novo, até 5 vezes |
| Limite diário | Para e guarda as respostas. Repita o comando depois da meia-noite do Pacífico (EUA) |
| Chave inválida ou modelo inexistente | Para na primeira chamada e mostra o motivo |
| Interrupção, por exemplo `Ctrl+C` | Repita o mesmo comando: só o que falta é pedido |

O Google não publica o limite gratuito de cada modelo. Veja o seu em https://aistudio.google.com/rate-limit
e, se precisar, mude a pausa com `--pausa 10`.

Para o GitHub Actions também medir com o Gemini quando o detector mudar, cadastre a chave como segredo. O
comando pede o valor sem mostrá-lo:

```powershell
gh secret set GEMINI_API_KEY
```

## 8. Revisar os rótulos

Leia `avaliacao/conjunto.json`. Para cada tema, confira se a afirmação `apoiada` decorre do trecho, se a
`contradita` o contraria e se a `sem_apoio` não é tratada por ele. Corrija o que discordar, mude
`revisao_humana` para `true` e meça de novo.

## 9. Langfuse local (opcional)

O Langfuse sobe seis contêineres e usa alguns gigabytes de memória. No `.env`, invente os valores de
`LANGFUSE_PUBLIC_KEY` (começa com `pk-lf-`), `LANGFUSE_SECRET_KEY` (começa com `sk-lf-`) e `LANGFUSE_SENHA`.

```powershell
docker compose -f docker-compose.langfuse.yml up -d
```

A primeira vez leva alguns minutos. Reinicie o trabalhador, envie um pedido e entre em
http://localhost:3000 com o e-mail e a senha do `.env`. Esperado: um rastro `verificacao` com as etapas
`avaliar`, `aplicar_regras` e `gravar`, e a nota `apoio`.

## 10. Desligar

```powershell
docker compose -f docker-compose.langfuse.yml down
```

```powershell
docker compose down
```

Os dados ficam guardados. Para apagá-los também, acrescente `-v`.
