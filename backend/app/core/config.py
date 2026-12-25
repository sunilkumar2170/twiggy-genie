from math import isfinite
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT / ".env", ROOT / ".env.local"),
        extra="ignore",
        env_ignore_empty=True,
        hide_input_in_errors=True,
    )
    app_name: str = "Twiggy Genie"
    app_env: str = "development"
    mcp_public_host: str = Field("", pattern=r"^(?:[a-zA-Z0-9.-]+(?::\d+)?)?$")
    api_prefix: str = "/api"
    frontend_url: str = "http://localhost:3000"
    database_url: SecretStr
    eval_token_secret: SecretStr = Field(min_length=32)
    supabase_url: str = ""
    supabase_publishable_key: SecretStr = SecretStr("")
    supabase_jwt_secret: SecretStr = SecretStr("")
    order_confirmation_ttl_seconds: int = Field(300, gt=0, le=300)
    delivery_kmh: float = Field(24, gt=0)
    status_seconds: tuple[int, int, int, int] = (15, 30, 60, 90)
    langsmith_endpoint: str = "https://aws.api.smith.langchain.com"
    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_project: str = "twiggy-genie"
    langsmith_agent_id: str = "twiggy-genie"
    langsmith_agent_environment: str = "local"
    langsmith_tracing: bool = False
    input_usd_per_million: float | None = Field(None, ge=0)
    output_usd_per_million: float | None = Field(None, ge=0)

    @field_validator("input_usd_per_million", "output_usd_per_million", mode="before")
    @classmethod
    def optional_rate(cls, value):
        try:
            rate = float(value)
            return rate if isfinite(rate) and rate >= 0 else None
        except (TypeError, ValueError):
            return None

    @field_validator("langsmith_tracing", mode="before")
    @classmethod
    def opt_in(cls, value):
        return str(value).strip().lower() in {"1", "true", "yes", "on"}

    @property
    def trace_environment(self):
        return "production" if self.app_env == "production" else self.langsmith_agent_environment.lower()

    embedding_provider: Literal["local", "gemini", "catalogue", "off"] = "local"
    embedding_model: str = ""
    embedding_dimensions: int = Field(384, gt=0, le=3072)
    embedding_version: str = "1"
    gemini_enabled: bool = True
    gemini_api_key: SecretStr = SecretStr("")
    gemini_model: str = "gemini-3.1-flash-lite"

    @model_validator(mode="after")
    def check(self):
        if sorted(set(self.status_seconds)) != list(self.status_seconds) or self.status_seconds[0] <= 0:
            raise ValueError("Invalid status schedule")
        if self.app_env == "production":
            from urllib.parse import urlsplit

            from sqlalchemy.engine import make_url

            url = make_url(self.database_url.get_secret_value())
            project = urlsplit(self.supabase_url)
            site = urlsplit(self.frontend_url)
            if (
                site.scheme != "https"
                or not site.hostname
                or "." not in site.hostname
                or site.hostname.endswith((".localhost", ".local"))
                or site.hostname.split(".")[-1].isdigit()
                or self.frontend_url != f"https://{site.hostname}"
                or "." not in self.mcp_public_host
                or project.scheme != "https"
                or not (project.hostname or "").endswith(".supabase.co")
                or not self.supabase_publishable_key.get_secret_value()
                or url.drivername != "postgresql+psycopg"
                or not (url.host or "").endswith(".pooler.supabase.com")
                or url.username != "twiggy_runtime." + project.hostname.split(".")[0]
                or url.database != "postgres"
                or url.port != 5432
                or set(url.query) - {"sslmode", "sslrootcert"}
                or url.query.get("sslmode") not in ("require", "verify-ca", "verify-full")
            ):
                raise ValueError(
                    "Production needs public HTTPS origins and the restricted Supabase TLS pooler"
                )
        return self

    def validate_database(self):
        url = self.database_url.get_secret_value()
        if not url.startswith("postgresql+psycopg://") or "YOUR_NEW_PASSWORD" in url:
            raise ValueError("Configure DATABASE_URL")
        return self


settings = Settings()
