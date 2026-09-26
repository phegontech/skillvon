# app/core/config.py
from typing import List
import json
from typing import Any
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppSettings(BaseSettings):

    # BASIC
    PROJECT_NAME: str
    BACKEND_URL: str
    FRONTEND_URL: str
    RESET_PASSWORD_URL: str
    VERSION: str

    # --- DATABASE --
    DATABASE_URL: str

    # JWT
    SECRET_JWT_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_DAYS: int = 60

    # Email
    MAIL_USERNAME: str
    MAIL_PASSWORD: str
    MAIL_FROM: str
    MAIL_PORT: int = 587
    MAIL_HOST: str = "smtp.gmail.com"

    ADMIN_NOTIFICATION_EMAIL: str

    # CORS
    ALLOWED_ORIGINS: List[str]
    ALLOWED_HOSTS: List[str]

    # R2 Storage
    R2_ENDPOINT: str
    R2_ACCESS_KEY: str
    R2_SECRET_KEY: str
    R2_BUCKET_NAME: str
    R2_PUBLIC_URL: str

    # YouTube API
    YOUTUBE_CLIENT_ID: str
    YOUTUBE_CLIENT_SECRET: str
    YOUTUBE_REFRESH_TOKEN: str

    # GOOGLE OAUTH CREDENTIAL
    GOOGLE_CLIENT_ID: str
    GOOGLE_CLIENT_SECRET: str
    GOOGLE_REDIRECT_URL: str
    GOOGLE_AUTH_BASE_URL: str

    # Payment URLS
    PAYMENT_CONFIRMATION_URL: str
    PAYMENT_CANCEL_URL: str

    # PAYMENT
    PAYSTACK_SECRET_KEY: str
    PAYSTACK_PUBLIC_KEY: str
    PAYSTACK_WEBHOOK_SECRET: str

    PAYSTACK_REDIRECT_URL: str
    PAYSTACK_INITIALIZE_URL: str
    PAYSTACK_VERIFY_URL: str
    PAYSTACK_BASE_URL: str

    # --- VALIDATORS ---
    @field_validator("ALLOWED_ORIGINS", "ALLOWED_HOSTS", mode="before")
    @classmethod
    def parse_list(cls, v: Any) -> list[str]:
        if isinstance(v, str):
            v = v.strip()
            # Handle wrapped quotes around JSON arrays like '["a", "b"]'
            if (v.startswith("'") and v.endswith("'")) or (
                v.startswith('"') and v.endswith('"')
            ):
                v = v[1:-1].strip()

            if v.startswith("[") and v.endswith("]"):
                try:
                    return json.loads(v)
                except json.JSONDecodeError:
                    pass

            # Fallback to comma-separated parsing
            return [i.strip().strip("'\"") for i in v.split(",") if i.strip()]
        return v

    # -- LOAD CONFIGURATION --
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


settings = AppSettings()
