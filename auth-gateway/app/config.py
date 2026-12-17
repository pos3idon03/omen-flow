"""Application settings loaded from environment."""

import logging
from functools import lru_cache

from pydantic import AliasChoices, Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_INSECURE_DEFAULTS = frozenset({"change-me-in-production", "dev-jwt-secret-change-me"})

logger = logging.getLogger(__name__)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "auth-gateway"
    app_env: str = "production"

    # Postgres that holds auth.users and the tables of the gateway. Needed for AUTH_PROVIDER=real
    auth_db_url: str = ""
    # Where uploaded profile pictures are kept. A volume, so they outlast the container
    avatar_dir: str = "/data/avatars"

    jwt_secret: str = "change-me-in-production"
    # How long a sign-in lasts. After it the person signs in again, however often the token was renewed
    jwt_expire_days: int = Field(
        default=7,
        gt=0,
        validation_alias=AliasChoices("JWT_EXPIRE_DAYS", "jwt_expire_days"),
    )
    # How long one token lasts. As long may somebody go on who lost a role or was deleted. The apps renew it in time
    access_token_minutes: int = Field(default=15, gt=0)
    # The backend asks with it what a user may do. Empty: nobody can ask
    auth_service_key: str = ""
    auth_provider: str = "real"  # real | mock

    mock_users_json: str = "[]"

    # False: only an administrator adds people
    signup_enabled: bool = True

    seed_admin_email: str = Field(
        default="admin@admin.com",
        validation_alias=AliasChoices("SEED_ADMIN_EMAIL", "seed_admin_email"),
    )
    seed_admin_password: str = Field(
        default="",
        validation_alias=AliasChoices("SEED_ADMIN_PASSWORD", "seed_admin_password"),
    )

    cors_origins: str = ""  # other sites that may call, comma-separated. Empty: none, as the apps call through their own address

    # SMTP for transactional emails (password reset)
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from_email: str = ""
    smtp_use_tls: bool = True

    # TOTP authenticator-app 2FA
    totp_encryption_key: str = ""
    totp_issuer_name: str = "OmenFlow"

    # Frontend URL for constructing reset links
    frontend_url: str = "http://localhost:3000"

    # Token / OTP lifetimes
    otp_expiry_minutes: int = 5
    reset_token_expiry_minutes: int = 15

    @field_validator("auth_service_key")
    @classmethod
    def _only_spaces_are_no_key(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def _warn_insecure_jwt_secret(self) -> "Settings":
        if self.jwt_secret in _INSECURE_DEFAULTS:
            if self.auth_provider == "real":
                raise ValueError(
                    "JWT_SECRET must be changed from the default when AUTH_PROVIDER=real. "
                    "Set a strong, random secret via the JWT_SECRET environment variable."
                )
            logger.warning("JWT_SECRET is set to an insecure default — acceptable only for mock/dev mode")
        return self

    @model_validator(mode="after")
    def _validate_database_config(self) -> "Settings":
        if self.auth_provider == "real" and not self.auth_db_url:
            raise ValueError("AUTH_PROVIDER=real requires AUTH_DB_URL")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
