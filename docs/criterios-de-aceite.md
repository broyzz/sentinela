# Conferência dos critérios de aceite

Conferidos em 2026-12-26. "Execução" quer dizer API, trabalhador e painel rodando em processos separados.
R3, R4, R7 e R8 foram conferidos de novo com `exemplos/sem_docker.py`, em que API e trabalhador dividem o
processo.

| Critério | Situação | Como foi conferido |
|---|---|---|
| R1: 202 em menos de 500 ms com modelo lento | Atendido | `test_responde_em_menos_de_500_ms_com_modelo_lento`. Na execução: 5 a 35 ms |
| R2: falha uma vez, termina na segunda | Atendido | `test_termina_na_segunda_tentativa` |
| R2: 3 falhas viram `falhou` com motivo | Atendido | `test_tres_falhas_encerram_com_o_motivo` e execução sem a chave do Gemini |
| R3: mesmo `id_externo`, mesmo `id` | Atendido | `test_pedido_repetido_gera_uma_so_analise`, 20 pedidos simultâneos em `test_banco.py` e execução |
| R4: 7 dias contra 30 dias é `contradita` | **Parcial** | Atendido com o simulado, em teste e na execução. Falta com o Gemini real |
| R4: sem trechos, tudo `sem_apoio` | Atendido | Regra fixa, que vale para qualquer avaliador (`aplicar_regras`). Teste e execução |
| R5: filtrar por modelo e versão do prompt | Atendido | `test_filtra_por_modelo_e_versao` e execução |
| R6: Langfuse fora do ar não atrapalha | Atendido | `test_langfuse_fora_do_ar_nao_atrapalha`, que também confere que o envio falhou. Com ele no ar: fluxo "Langfuse real" no Actions |
| R7: painel mostra a taxa de cada modelo | Atendido | `test_mostra_a_taxa_de_cada_modelo` e conferência visual ([captura](painel.png)) |
| R8: aviso no log acima do limite | Atendido | `test_alerta_no_log_quando_passa_do_limite` e execução |
| R9: queda além da tolerância reprova | Atendido | Piora proposital em um ramo temporário: o GitHub Actions falhou na trava. Com o Gemini, falta o segredo |

## Pendências

- Executar o avaliador com o Gemini real e medir precisão, cobertura, tempo e custo.
  O comando já foi testado com respostas simuladas, incluindo limites e interrupções.
- Medir o DeepEval com o mesmo modelo. Idem.
- Revisar os 60 rótulos do conjunto.
- Subir o `docker-compose.yml` nesta máquina. Ele já foi testado no GitHub Actions.
