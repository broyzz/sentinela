from fastapi import FastAPI

app = FastAPI(title="sentinela")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
