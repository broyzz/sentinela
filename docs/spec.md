# Spec: Sentinela

Situação: aprovada para desenvolvimento. Os números são metas, não resultados.

## Problema
Empresas colocam IA em produção e só descobrem respostas inventadas quando o cliente reclama.

## Objetivo
Conferir se cada afirmação de uma resposta tem apoio nas fontes, registrar o resultado e mostrar a evolução.

## Fora do escopo
- Verificar fatos na internet: a conferência usa só as fontes recebidas
- Corrigir ou bloquear respostas
- Substituir o Langfuse
- Atender várias empresas, com login e cobrança

## Requisitos
- **R1. Recebimento:** aceitar pergunta, resposta e trechos, e devolver um identificador sem esperar a análise.
- **R2. Fila:** analisar em segundo plano, com novas tentativas em caso de falha.
- **R3. Sem duplicar:** o mesmo pedido enviado duas vezes gera uma só análise.
- **R4. Análise:** separar a resposta em afirmações e classificar cada uma como `apoiada`, `contradita` ou `sem_apoio`, indicando o trecho.
- **R5. Registro:** guardar resultado, modelo avaliado, versão do prompt, tempo e custo.
- **R6. Rastreamento:** registrar as etapas no Langfuse, com a nota final.
- **R7. Painel:** mostrar a taxa de alucinação por dia, modelo e versão do prompt.
- **R8. Alerta:** avisar no log quando a taxa passar do limite configurado.
- **R9. Trava de qualidade:** reprovar no GitHub Actions uma mudança que piore o detector.

## Interface
Porta 8003. PostgreSQL na porta 5443 e Redis na 6383.
- `POST /verificacoes` devolve 202 e um `id`:

```json
{
  "id_externo": "opcional-para-evitar-duplicidade",
  "origem": "consulta-legal",
  "modelo": "...",
  "versao_prompt": "v1",
  "pergunta": "...",
  "resposta": "...",
  "trechos": [{"id": "cdc-art-49", "texto": "..."}]
}
```

- `GET /verificacoes/{id}` devolve `pendente`, `concluida` ou `falhou`, com as afirmações.
- `GET /verificacoes?modelo=&versao_prompt=&limite=` lista as mais recentes com esses filtros. Incluída na T3
  porque o critério de aceite do R5 pede o filtro e a interface original não tinha rota para ele.

## Critérios de aceite
- **R1:** dado um pedido válido, então recebo 202 em menos de 500 ms, mesmo com o modelo lento.
- **R2:** dado um modelo que falha uma vez, então a análise termina na segunda tentativa.
- **R2:** dadas 3 falhas seguidas, então a situação vira `falhou` e guarda o motivo.
- **R3:** dado o mesmo `id_externo` duas vezes, então recebo o mesmo `id`.
- **R4:** dado o trecho "prazo de 7 dias" e a resposta "prazo de 30 dias", então a afirmação é `contradita`.
- **R4:** dada uma lista de trechos vazia, então as afirmações são `sem_apoio`.
- **R5:** dada uma análise concluída, então posso filtrá-la por modelo e versão do prompt.
- **R6:** dado o Langfuse fora do ar, então a análise continua funcionando.
- **R7:** dados registros de dois modelos, então o painel mostra a taxa de cada um.
- **R8:** dada uma taxa acima do limite, então o log registra um aviso.
- **R9:** dada uma queda além da tolerância, então o GitHub Actions falha.

## Erros e limites
- O modelo avaliador também erra. O painel mostra essa limitação.
- Limite de 20 trechos e 10.000 caracteres por resposta.
- Ocultar CPF e e-mail antes de gravar e de enviar ao modelo.
- Texto analisado é dado, nunca instrução para o avaliador.
- Os testes comuns usam um avaliador simulado.

## Métricas
- 60 afirmações rotuladas com as fontes e marcadas como "sem revisão humana" até eu revisar, 20 de cada tipo.
- Precisão e cobertura na detecção de problemas: meta inicial de 80% em cada.
- Tempo e custo por análise.

## Tarefas
- [x] **T1.** Formatos de entrada e saída, com testes.
- [x] **T2.** PostgreSQL e Redis no Docker Compose, e gravação.
- [x] **T3.** Rota que recebe e rota que consulta.
- [x] **T4.** Fila, novas tentativas e proteção contra duplicidade.
- [ ] **T5.** Análise com avaliador simulado e depois com modelo real. *(código pronto e testado com respostas
  simuladas; falta executar com o Gemini real, que depende da chave)*
- [ ] **T6.** Conjunto rotulado e medição do detector. *(conjunto e medição prontos, medidos com o avaliador
  simulado; falta medir o Gemini e o DeepEval, que dependem da chave, e a revisão humana dos rótulos)*
- [x] **T7.** Langfuse e OpenTelemetry.
- [ ] **T8.** Painel em Streamlit e alerta.
- [ ] **T9.** Trava no GitHub Actions e README.

## Decisões tomadas
- O Langfuse roda localmente e é opcional: o sistema funciona sem ele.
- A fila usa a biblioteca mais simples que atenda R2 e R3. Registrar a comparação em `docs/decisoes.md`.
- O avaliador é escrito no projeto e depois comparado com o DeepEval.
- O modelo padrão é o Gemini, trocável por configuração.

Depende de: Docker instalado. Para testar, basta o formato acima; o Consulta Legal não precisa estar pronto.
