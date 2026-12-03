from pathlib import Path

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    APP_NAME: str = "JobPilot AI"
    APP_ENV: str = "development"
    SECRET_KEY: SecretStr
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=15, gt=0, le=60)
    REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=30, gt=0, le=365)
    AUTH_COOKIE_SECURE: bool = False
    RESUME_STORAGE_DIR: Path = Path("/app/private-resumes")
    RESUME_MAX_UPLOAD_SIZE_BYTES: int = Field(default=10 * 1024 * 1024, gt=0, le=100 * 1024 * 1024)
    RESUME_MAX_UNCOMPRESSED_SIZE_BYTES: int = Field(default=50 * 1024 * 1024, gt=0, le=500 * 1024 * 1024)
    RESUME_PROCESSING_STALE_MINUTES: int = Field(default=60, gt=0, le=1440)
    APPLICATION_APPROVAL_TTL_MINUTES: int = Field(default=30, gt=0, le=1440)
    NOTIFICATION_EXPIRY_DAYS: int = Field(default=90, gt=0, le=3650)
    NOTIFICATION_DISPATCH_INTERVAL_SECONDS: int = Field(default=60, gt=10, le=3600)
    EMAIL_BACKEND: str = "log"
    EMAIL_FROM: str = "no-reply@jobpilot.local"
    SMTP_HOST: str | None = None
    SMTP_PORT: int = Field(default=587, ge=1, le=65535)
    SMTP_USERNAME: str | None = None
    SMTP_PASSWORD: SecretStr | None = None
    SMTP_STARTTLS: bool = True
    WHATSAPP_API_VERSION: str = "v21.0"
    WHATSAPP_PHONE_NUMBER_ID: str | None = None
    WHATSAPP_ACCESS_TOKEN: SecretStr | None = None
    WHATSAPP_APP_SECRET: SecretStr | None = None
    WHATSAPP_WEBHOOK_VERIFY_TOKEN: SecretStr | None = None
    WHATSAPP_TEMPLATE_NAME: str | None = None
    WHATSAPP_TEMPLATE_LANGUAGE: str = "en"
    DISCOVERY_TECH_INTERVAL_SECONDS: int = Field(default=3600, gt=60, le=604800)
    DISCOVERY_GOV_INTERVAL_SECONDS: int = Field(default=21600, gt=60, le=604800)
    MATCH_SCORE_WEIGHTS: dict[str, float] = Field(default_factory=lambda: {
        "skills": 0.35, "education": 0.20, "experience": 0.20,
        "eligibility_fit": 0.10, "preferences": 0.10, "other_preferences": 0.05,
    })
    DATABASE_URL: str = "postgresql+asyncpg://jobpilot:jobpilot@localhost:5432/jobpilot"
    REDIS_URL: str = "redis://localhost:6379/0"
    LLM_PROVIDER: str = "ollama"
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    OLLAMA_MODEL: str = "qwen3:8b"
    OLLAMA_TIMEOUT_SECONDS: int = 120
    CORS_ORIGINS: str = "http://localhost:3000"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @field_validator("SECRET_KEY")
    @classmethod
    def require_strong_secret(cls, value: SecretStr) -> SecretStr:
        if len(value.get_secret_value().encode("utf-8")) < 32:
            raise ValueError("SECRET_KEY must contain at least 32 bytes of cryptographic secret material")
        return value

    @field_validator("MATCH_SCORE_WEIGHTS")
    @classmethod
    def validate_match_weights(cls, value: dict[str, float]) -> dict[str, float]:
        if not value or any(weight < 0 or weight != weight or weight == float("inf") for weight in value.values()):
            raise ValueError("MATCH_SCORE_WEIGHTS must contain finite non-negative weights")
        if sum(value.values()) <= 0:
            raise ValueError("MATCH_SCORE_WEIGHTS must contain a positive total weight")
        return value

    @model_validator(mode="after")
    def validate_production_origins(self):
        if self.APP_ENV.lower() == "production":
            origins = self.cors_origins
            if not origins or "*" in origins or any(not origin.startswith("https://") for origin in origins):
                raise ValueError("Production CORS_ORIGINS must list exact HTTPS origins")
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]

    @property
    def refresh_cookie_secure(self) -> bool:
        return self.AUTH_COOKIE_SECURE or self.APP_ENV.lower() == "production"


settings = Settings()
