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
