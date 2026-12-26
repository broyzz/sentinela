"""Configurações lidas do ambiente ou do arquivo .env."""

from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    log_level: str = "INFO"
    database_url: str = "postgresql://sentinela:sentinela@127.0.0.1:5443/sentinela"
    redis_url: str = "redis://127.0.0.1:6383/0"
    avaliador: Literal["gemini", "simulado"] = "gemini"
    gemini_api_key: SecretStr = SecretStr("")
    modelo_avaliador: str = "gemini-3.5-flash-lite"
    langfuse_public_key: str = ""
    langfuse_secret_key: SecretStr = SecretStr("")
    langfuse_base_url: str = "http://127.0.0.1:3000"  # nunca a nuvem por engano
    limite_taxa_alucinacao: float = Field(default=0.2, ge=0, le=1)
    alerta_janela_horas: int = Field(default=24, gt=0)
    alerta_minimo_afirmacoes: int = Field(default=10, gt=0)
    espera_nova_tentativa_ms: int = 2_000


settings = Settings()
