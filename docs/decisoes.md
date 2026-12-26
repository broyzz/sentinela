# Decisões

Registro do que foi decidido, do motivo e da alternativa descartada.

## T1. Formatos

**CPF e e-mail são ocultos na entrada.** A troca acontece na validação do pedido, então nenhum outro
módulo vê o texto original. Alternativa descartada: ocultar em cada ponto de gravação e envio, porque
bastaria esquecer um deles para vazar.

**CPF sem pontuação só é oculto se os dígitos verificadores conferirem.** Isso evita apagar telefones e
protocolos de 11 dígitos. Com a pontuação típica, é oculto sempre.

**Identificadores com CPF ou e-mail são recusados (422).** Trocar `id_externo` por `[CPF]` faria dois
pedidos diferentes parecerem o mesmo.

**Consequência conhecida:** dois CPFs ou e-mails diferentes viram o mesmo marcador. O avaliador não
percebe uma troca de CPF entre a fonte e a resposta.

**Limites extras.** A spec limita a resposta a 10.000 caracteres. O mesmo limite vale para a pergunta e
cada trecho, porque textos sem limite tornariam o custo por análise imprevisível.

## T2. Banco

**SQL direto com psycopg.** São duas tabelas e poucas consultas. Alternativa descartada: SQLAlchemy com
Alembic, que traria mais camadas do que o projeto precisa agora.

**Tabelas criadas na inicialização, com `CREATE TABLE IF NOT EXISTS`.** Consequência: mudar uma coluna
existente exige um comando manual. Se o esquema passar a mudar com frequência, vale adotar migrações.

**`id_externo` é único por origem.** Dois sistemas diferentes podem usar o mesmo número sem colidir.

**Testes sem Docker.** Localmente, usam um PostgreSQL embutido (`pixeltable-pgserver`) e um Redis
simulado (`fakeredis`). No GitHub Actions, usam os serviços reais do `docker-compose.yml`. Assim,
`uv run pytest` funciona em qualquer máquina e a integração real também é verificada.

## T3. Rotas

**Rota nova: `GET /verificacoes` com filtros.** O critério de aceite do R5 pede filtro por modelo e versão
do prompt, mas a interface da spec só previa a consulta por `id`. A spec foi atualizada.

**`id_externo` repetido com conteúdo diferente devolve a análise original.** É o que o R3 pede. Quem
quiser analisar um conteúdo novo deve enviar outro `id_externo`.

## T4. Fila

| Biblioteca | Novas tentativas | Duplicidade | Windows | Observação |
|---|---|---|---|---|
| **Dramatiq** (escolhida) | Prontas, com espera crescente | Não tem; feita no banco | Funciona | Reentrega mensagens de um trabalhador que caiu |
| RQ | Prontas | Por `job_id` | O trabalhador padrão usa `fork`, que não existe no Windows | Exigiria outro tipo de trabalhador para desenvolver aqui |
| arq | Prontas | Por `job_id` | Funciona | Só assíncrona; o restante do projeto é síncrono |
| Celery | Prontas | Não tem | Sem suporte oficial | Muito mais configuração |

**A duplicidade é resolvida no PostgreSQL, com restrição de unicidade.** Vale mesmo com pedidos
simultâneos e não expira, ao contrário de uma chave na fila.

**O banco conta as tentativas, não a fila.** Assim a consulta mostra a contagem e o motivo real. O limite
da fila (20) é maior de propósito: cobre o PostgreSQL fora do ar, sem gastar as 3 tentativas do modelo.

**Redis fora do ar no recebimento devolve 503 e descarta o registro.** Quem enviou sabe que precisa
repetir, e o reenvio com o mesmo `id_externo` funciona.

**Limitações conhecidas:**
- Se a API cair entre gravar e enfileirar, o registro fica `pendente` e não é analisado. Resolver exigiria
  uma varredura periódica; a janela é de milissegundos e o custo não se justifica agora.
- A fila entrega "pelo menos uma vez". Se um trabalhador cair no meio, o modelo pode ser chamado de novo,
  mas só um resultado é gravado.

## T5. Avaliadores

**Modelo padrão: `gemini-3.5-flash-lite`.** É o Flash-Lite estável mais recente, tem nível gratuito e custa
US$ 0,30 / US$ 2,50 por milhão de tokens de entrada / saída (página de preços lida em 2026-12-26). Se a
medição da T6 ficar abaixo da meta, o próximo a testar é o `gemini-3.8-flash`, mais caro.

**Interactions API, e não `generateContent`.** É a que a documentação atual do Google recomenda.

**`store=false`.** Por padrão, o Google guarda cada interação por até 55 dias. Atenção: no nível
gratuito, o Google pode usar os dados enviados para melhorar produtos. Com dados de clientes, use o nível
pago.

**Repetição do SDK desligada.** Ele repete até 5 vezes por conta própria; somado às 3 tentativas da fila,
uma falha geraria até 15 chamadas. Um teste cobre isso.

**Uma única chamada separa e classifica.** Alternativa descartada: uma chamada para separar e outra por
afirmação. Seria talvez mais precisa, mas multiplicaria o custo e o tempo.

**Regras aplicadas depois do modelo.** Uma afirmação `apoiada` ou `contradita` precisa citar um trecho que
existe. Sem isso, vira `sem_apoio`. É também o que garante o critério da lista de trechos vazia.

**Proteção contra instruções no texto.** As regras ficam em `system_instruction` e o texto analisado vai
separado, em JSON. Isso reduz o risco, mas não o elimina.

**Custo desconhecido fica vazio.** Um modelo fora da tabela `PRECOS` grava custo nulo, em vez de zero.

**O avaliador simulado compara palavras.** Existe para testar o sistema sem custo. Seus acertos não dizem
nada sobre a qualidade do Gemini.

## T6. Conjunto rotulado e medição

**20 temas fictícios, com uma afirmação de cada tipo.** Foram criados por IA e estão **sem revisão
humana**. Depois de revisar, mude `revisao_humana` para `true` em `avaliacao/conjunto.json`.

**Cada pedido leva o trecho certo e dois de outros temas**, para imitar uma busca real.

**Problema = `contradita` ou `sem_apoio`.** Precisão: dos avisos dados, quantos eram problema. Cobertura:
dos problemas existentes, quantos foram avisados.

**Ponto de comparação:** como dois terços do conjunto são problemas, um detector que acusasse tudo teria
66,7% de precisão e 100% de cobertura. Os 68% de precisão do avaliador simulado mal superam isso.

**As regras do simulado não foram ajustadas depois de ver os erros.** Ajustar ao próprio conjunto
melhoraria o número sem melhorar o detector.

**Comparação com o DeepEval em grupo opcional** (`--group comparacao`), porque ele traz dezenas de pacotes
que o sistema não usa. A telemetria dele fica desligada. A métrica `FaithfulnessMetric` usa
`penalize_ambiguous_claims=True`; sem isso, uma afirmação sem apoio contaria como correta.

## T7. Rastreamento

**SDK do Langfuse, que já é baseado em OpenTelemetry.** Cada etapa (`avaliar`, `aplicar_regras`,
`gravar`) é um *span* dentro de `verificacao`. Alternativa descartada: exportar com o OpenTelemetry puro,
que exigiria escrever à mão os atributos que o Langfuse espera.

**O id do rastro é derivado do id da verificação.** As novas tentativas aparecem no mesmo rastro, e dá
para ir de um ao outro sem guardar mais nada.

**Nota `apoio`:** parte das afirmações que é apoiada, de 0 a 1. Uma resposta sem afirmações fica sem nota.

**Endereço padrão local.** O padrão do SDK é a nuvem do Langfuse. Aqui o padrão é `127.0.0.1`, para nunca
enviar dados para fora por engano.

**Arquivo próprio, `docker-compose.langfuse.yml`.** O Langfuse sobe seis contêineres. Separado, quem não
usa não paga esse peso.

## T8. Painel e alerta

**Taxa por afirmação, não por resposta.** Uma resposta com um erro em dez afirmações é diferente de uma
toda inventada. As contagens são somadas antes da divisão, para um dia com poucas análises não pesar
igual a um dia cheio.

**Uma taxa por avaliador.** O painel não mistura resultados do Gemini e do simulado, porque cada um erra
de um jeito.

**Dia no fuso de São Paulo**, pela data em que o pedido chegou.

**Alerta calculado ao fim de cada análise**, por modelo e versão do prompt, nas últimas 24 horas. Exige ao
menos 10 afirmações, para um único erro não disparar o aviso. Enquanto a taxa seguir alta, o aviso se
repete a cada análise. Alternativa descartada: um agendador separado, que seria mais um processo.

## T9. Trava de qualidade

**Em cada push, a trava mede o avaliador simulado** e compara com `avaliacao/resultados/simulado.json`. É
grátis e não varia. Ela protege as regras, a medição e o conjunto, mas **não** percebe uma piora no prompt
do Gemini.

**Para o Gemini, há dois complementos:**
- Um teste falha se o prompt mudar e o resultado publicado for de outra versão. Isso obriga a medir de novo.
- O fluxo `detector.yml` mede com o modelo real quando o código do detector muda. Ele depende do segredo
  `GEMINI_API_KEY` e, sem ele, só avisa que não mediu.

**Tolerância de 5 pontos.** O conjunto é pequeno e o modelo real varia entre execuções. Uma margem menor
reprovaria mudanças boas por acaso.

## Demonstração sem Docker

**Um script, `exemplos/sem_docker.py`, com o PostgreSQL embutido e o Redis simulado que os testes já
usavam.** Quem avalia o projeto vê o painel com um comando, sem instalar o Docker nem criar uma chave. O
`docker-compose.yml` continua sendo o modo principal. Alternativa descartada: trocar o PostgreSQL por SQLite
na demonstração, que exigiria um segundo código de banco.

**O trabalhador roda no mesmo processo da API**, para bastar um terminal. No uso normal, são separados.

**O histórico fictício é opcional** (`--historico`). A API não aceita data no pedido, então o script analisa
as respostas com o avaliador simulado e recua a data direto no banco. Os modelos se chamam
`modelo-ficticio-a` e `modelo-ficticio-b`, para ninguém confundir com um resultado.

## Medição à prova de limites

**Cada resposta é gravada na hora**, em `avaliacao/resultados/parcial-*.jsonl`, fora do Git. O nível gratuito
tem limite diário, e perder dezenas de chamadas por causa da última seria caro. O nome do arquivo inclui o
modelo e a versão do prompt, para nunca misturar respostas de versões diferentes. O resultado só é publicado
com as 60 afirmações.

**Pausa padrão de 6 s com o Gemini**, cerca de 10 chamadas por minuto. É uma escolha conservadora: a página de
limites, lida em 2026-12-26, não informa o valor do `gemini-3.5-flash-lite` no nível gratuito.

**As esperas não entram no tempo médio.** Só conta a chamada que deu certo.

**Os testes do DeepEval ficam em `avaliacao/`**, e não em `tests/`, porque ele é um grupo opcional. O GitHub
Actions roda os dois.

## Teste do Langfuse fora do ar

**O teste encerra o cliente dentro dele mesmo**, com limite de envio de 1 s, e confere que o envio falhou. Antes, o
SDK tentava enviar de novo ao fim do pytest, o que atrasava o encerramento e mostrava erros no terminal.
