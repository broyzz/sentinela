# Como testar

Comandos para o PowerShell, na pasta do projeto.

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

Esperado: todos passam e 1 é pulado. O pulado exige um Langfuse real e roda no GitHub Actions.

```powershell
uv run python -m sentinela.medicao --avaliador simulado --conferir
```

Esperado: precisão de 68,0%, cobertura de 85,0% e `APROVADO`.

Para ver a trava reprovar, mude `COBERTURA_MINIMA` de `0.6` para `0.95` em
`src/sentinela/avaliadores/simulado.py` e repita o comando. Esperado: `REPROVADO`. Depois, desfaça.

## 7. Medir com o Gemini real

Precisa da chave no `.env`. São 60 chamadas. No nível gratuito, se aparecer erro 429, acrescente
`--pausa 6`.

```powershell
uv run python -m sentinela.medicao --avaliador gemini --salvar
```

Comparação com o DeepEval, com cerca de 180 chamadas:

```powershell
uv run --group comparacao python avaliacao/comparar_deepeval.py
```

Os resultados vão para `avaliacao/resultados/`. A meta é 80% de precisão e de cobertura.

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
