"""Configurações lidas do ambiente ou do arquivo .env."""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    log_level: str = "INFO"
    database_url: str = "postgresql://sentinela:sentinela@127.0.0.1:5443/sentinela"
    redis_url: str = "redis://127.0.0.1:6383/0"
    avaliador: str = "simulado"
    espera_nova_tentativa_ms: int = 2_000


settings = Settings()
