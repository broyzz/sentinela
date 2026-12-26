# sentinela

Detecção e registro de alucinações em respostas de IA

Em desenvolvimento. O plano está em [docs/spec.md](docs/spec.md).

## Como rodar

```powershell
uv sync
Copy-Item .env.example .env
uv run fastapi dev src/sentinela/main.py --port 8003
```

## Qualidade

```powershell
uv run pytest
uv run ruff check .
uv run mypy
```
