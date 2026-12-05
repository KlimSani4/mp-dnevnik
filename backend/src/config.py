"""Application configuration using pydantic-settings."""

import json
from functools import lru_cache
from typing import Any

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # Application
    APP_ENV: str = "development"
    APP_DEBUG: bool = False
    APP_SECRET_KEY: str

    # Database
    DATABASE_URL: str

    # Redis
    REDIS_URL: str = "redis://localhost:6379/0"

    # JWT
    JWT_SECRET_KEY: str
    JWT_ALGORITHM: str = "HS256"
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = 30

    # Telegram
    TELEGRAM_BOT_TOKEN: str = ""
    TELEGRAM_BOT_USERNAME: str = "nexora_mpu_bot"  # вход на сайте через бота
    TELEGRAM_WEBHOOK_URL: str = ""
    TELEGRAM_WEBHOOK_SECRET: str = ""
    # Свои иконки (кастомные эмодзи) в сообщениях и на кнопках. Telegram пускает их
    # только если у владельца бота Premium; выключено — обычные эмодзи.
    TELEGRAM_CUSTOM_EMOJI: bool = False
    # Сайт для кнопок «Открыть на сайте». WEBAPP_URL (https) — тот же сайт как мини-апп
    # Telegram: кнопки открывают его внутри Telegram. Пусто — обычная ссылка на SITE_URL.
    SITE_URL: str = "https://nexora.digitaldrugs.tech"
    TELEGRAM_WEBAPP_URL: str = ""

    # VK
    VK_CLIENT_ID: str = ""
    VK_REDIRECT_URI: str = ""
    VK_SERVICE_TOKEN: str = ""

    # CORS
    CORS_ORIGINS: list[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
        "https://nexora.digitaldrugs.tech",
    ]

    # Logging
    LOG_LEVEL: str = "INFO"

    @field_validator("CORS_ORIGINS", mode="before")
    @classmethod
    def parse_cors_origins(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            try:
                result: list[str] = json.loads(v)
                return result
            except json.JSONDecodeError:
                return [origin.strip() for origin in v.split(",")]
        if isinstance(v, list):
            return [str(x) for x in v]
        return []

    @property
    def is_production(self) -> bool:
        return self.APP_ENV == "production"

    @property
    def is_development(self) -> bool:
        return self.APP_ENV == "development"


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()


settings = get_settings()
