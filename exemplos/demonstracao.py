"""Envia pedidos fictícios de dois modelos, para ver o painel e o alerta funcionando.

uv run python exemplos/demonstracao.py
"""

import time

import httpx

API = "http://127.0.0.1:8003"
CERTA = "O plano mensal pode ser cancelado sem multa."
ERRADA = "O plano mensal tem multa de 20%."
TRECHO = {
    "id": "plano-mensal",
    "texto": "O plano mensal pode ser cancelado sem multa a qualquer hora.",
}

# modelo, versão do prompt, respostas certas, respostas erradas
CENARIOS = [
    ("demo-a", "v1", 9, 3),
    ("demo-a", "v2", 11, 1),
    ("demo-b", "v1", 6, 6),
]


def main() -> None:
    ids = []
    with httpx.Client(base_url=API, timeout=10) as cliente:
        for modelo, versao, certas, erradas in CENARIOS:
            for resposta in [CERTA] * certas + [ERRADA] * erradas:
                pedido = {
                    "origem": "demonstracao",
                    "modelo": modelo,
                    "versao_prompt": versao,
                    "pergunta": "Posso cancelar o plano mensal?",
                    "resposta": resposta,
                    "trechos": [TRECHO],
                }
                recebido = cliente.post("/verificacoes", json=pedido)
                recebido.raise_for_status()
                ids.append(recebido.json()["id"])
        print(f"{len(ids)} pedidos enviados. Aguardando as análises...")

        for id in ids:
            while (situacao := cliente.get(f"/verificacoes/{id}").json()["situacao"]) == "pendente":
                time.sleep(0.5)
            if situacao == "falhou":
                print(f"{id} falhou: consulte GET /verificacoes/{id}")
    print("Pronto. Abra o painel para ver a taxa de cada modelo.")


if __name__ == "__main__":
    main()
