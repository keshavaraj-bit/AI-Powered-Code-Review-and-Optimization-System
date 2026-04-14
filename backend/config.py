"""
Application configuration using Pydantic Settings.
Reads from environment variables or a .env file.
"""
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Google Gemini
    gemini_api_key: str = ""

    # GitHub
    github_token: str = ""

    # Server
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    debug: bool = False

    # Analysis limits
    max_file_size_kb: int = 512
    max_github_files: int = 20
    llm_timeout_seconds: int = 60


settings = Settings()
