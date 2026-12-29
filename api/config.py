"""Configuración de la nube. Todos los secretos vienen de variables de entorno."""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="", case_sensitive=False)

    database_url: str = "sqlite:///./nube.db"
    caja_token_sha256: str
    panel_user: str
    panel_password_sha256: str
