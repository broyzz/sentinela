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
