"""Roda o sistema inteiro sem Docker e sem chave: API, trabalhador e painel em um só comando.

uv run python exemplos/sem_docker.py
uv run python exemplos/sem_docker.py --historico   (inclui 14 dias fictícios, para ver a evolução)

Usa um PostgreSQL embutido, um Redis simulado e, sem GEMINI_API_KEY, o avaliador simulado. Serve
para experimentar na própria máquina. Os dados ficam em .dados-locais/. Encerre com Ctrl+C.
"""

import os
import random
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pixeltable_pgserver
from demonstracao import CERTA, ERRADA, TRECHO
from dotenv import dotenv_values
from fakeredis import TcpFakeServer

RAIZ = Path(__file__).parent.parent
PASTA = RAIZ / ".dados-locais"
PORTA_API = 8003
PORTA_PAINEL = 8501

DIAS_DE_HISTORICO = 14
RESPOSTAS_POR_DIA = 20
# modelo e chance de erro no primeiro e no último dia do histórico
HISTORICO = [("modelo-ficticio-a", 0.35, 0.05), ("modelo-ficticio-b", 0.20, 0.45)]


def preparar_ambiente() -> None:
    """Precisa rodar antes de importar o sentinela, que lê a configuração ao ser importado."""
    PASTA.mkdir(exist_ok=True)
    postgres = pixeltable_pgserver.get_server(PASTA / "postgres", cleanup_mode="stop")
    servidor_redis = TcpFakeServer(("127.0.0.1", 0))
    servidor_redis.daemon_threads = True  # sem isto, as conexões abertas impediriam o Ctrl+C
    threading.Thread(target=servidor_redis.serve_forever, daemon=True).start()
    os.environ["DATABASE_URL"] = postgres.get_uri()
    os.environ["REDIS_URL"] = f"redis://127.0.0.1:{servidor_redis.server_address[1]}/0"
    if not (os.environ.get("GEMINI_API_KEY") or dotenv_values(".env").get("GEMINI_API_KEY")):
        print("Sem GEMINI_API_KEY: usando o avaliador simulado, que só compara palavras.")
        os.environ["AVALIADOR"] = "simulado"


def criar_historico() -> None:
    """Analisa respostas fictícias com o avaliador simulado e recua a data de cada uma."""
    from sentinela import analise, banco, fila
    from sentinela.avaliadores.simulado import AvaliadorSimulado
    from sentinela.formatos import PedidoVerificacao

    print("Criando o histórico fictício...", flush=True)
    sorteio = random.Random(1)  # o mesmo histórico em toda execução
    agora = datetime.now(UTC)
    for atraso in range(DIAS_DE_HISTORICO, 0, -1):
        dia = agora - timedelta(days=atraso)
        avanco = (DIAS_DE_HISTORICO - atraso) / (DIAS_DE_HISTORICO - 1)
        for modelo, inicial, final in HISTORICO:
            chance_de_erro = inicial + (final - inicial) * avanco
            for numero in range(RESPOSTAS_POR_DIA):
                errada = sorteio.random() < chance_de_erro
                pedido = PedidoVerificacao.model_validate(
                    {
                        "id_externo": f"{modelo}-{dia:%Y-%m-%d}-{numero}",
                        "origem": "historico-ficticio",
                        "modelo": modelo,
                        "versao_prompt": "v1",
                        "pergunta": "Posso cancelar o plano mensal?",
                        "resposta": ERRADA if errada else CERTA,
                        "trechos": [TRECHO],
                    }
                )
                id, novo = banco.registrar_pedido(fila.obter_pool(), pedido)
                if not novo:
                    continue  # já criado em uma execução anterior
                analise.executar(fila.obter_pool(), AvaliadorSimulado, id)
                with fila.obter_pool().connection() as conexao:
                    conexao.execute(
                        "UPDATE verificacoes SET criada_em = %s, concluida_em = %s WHERE id = %s",
                        (dia, dia, id),
                    )


def main() -> None:
    preparar_ambiente()
    if "--historico" in sys.argv[1:]:
        criar_historico()

    import dramatiq
    import uvicorn

    from sentinela import fila

    # No uso normal, o trabalhador é outro processo. Aqui ele roda neste, para bastar um terminal.
    trabalhador = dramatiq.Worker(fila.broker, worker_threads=4)
    trabalhador.start()
    painel = subprocess.Popen(
        [sys.executable, "-m", "streamlit", "run", str(RAIZ / "src/sentinela/painel.py")]
        + ["--server.port", str(PORTA_PAINEL), "--server.headless", "true"]
        + ["--server.address", "127.0.0.1", "--browser.gatherUsageStats", "false"]
    )
    print(f"API:    http://127.0.0.1:{PORTA_API}/docs")
    print(f"Painel: http://127.0.0.1:{PORTA_PAINEL}")
    print("Em outro terminal: uv run python exemplos/demonstracao.py", flush=True)
    try:
        uvicorn.run("sentinela.main:app", port=PORTA_API)
    finally:
        painel.terminate()
        trabalhador.stop()


if __name__ == "__main__":
    main()
