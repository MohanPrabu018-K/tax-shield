from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    MONGODB_URL: str = "mongodb://localhost:27017"
    MONGODB_DB_NAME: str = "tax_shield"
    SECRET_KEY: str = "dev-secret-key-change-in-production"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440
    FRONTEND_URL: str = "http://localhost:3000"
    # Phase 1 foundation: free-tier safety caps (never auto-bill).
    MAX_UPLOAD_BYTES: int = 10 * 1024 * 1024
    AUTH_RATE_LIMIT: int = 200  # login/register attempts per 15 min per IP (generous; E2E-safe)
    AUTH_RATE_WINDOW_SECONDS: int = 900
    # Commercial: bootstrap admin emails (comma-separated). Empty = no admins.
    # SECURITY: never ship a default admin email - registration is open, so a
    # hardcoded default would let anyone who registers that address (or any
    # guessable default) become platform admin. Set explicitly per deployment.
    ADMIN_EMAILS: str = ""
    # Password policy
    MIN_PASSWORD_LEN: int = 8
    # Pilot environment & backup seal
    BACKUP_SEAL_SECRET: str | None = None
    BACKUP_SEAL_PREVIOUS_SECRETS: str | None = None
    ZERO_COST_POLICY: str = "ENFORCED"
    # TaxShield Professional settings (Phases 1-12)
    VAULT_ENCRYPTION_KEY: str = ""
    DEFAULT_EMAIL_PROVIDER: str = "mock_email"
    DEFAULT_WHATSAPP_PROVIDER: str = "mock_whatsapp"
    DEFAULT_PAYMENT_GATEWAY: str = "mock_gateway"
    ALLOW_DEMO_AUTO_REGISTER: bool = False
    TAXSHIELD_GSTIN: str = "29AABCT1234F1Z5"

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()

# ---------------------------------------------------------------------------
# Production secret guard (fail closed).
# The dev-default SECRET_KEY is public (it ships in this repo). If a deployment
# marks APP_ENV/ENV=production but leaves the default (or a short) SECRET_KEY,
# anyone could forge JWTs. Refuse to start - same philosophy as vault_crypto.
# ---------------------------------------------------------------------------
_INSECURE_DEFAULT_SECRET_KEYS = {
    "",
    "dev-secret-key-change-in-production",
    "your-secret-key-change-in-production",
    "REPLACE_WITH_HIGH_ENTROPY_64_CHAR_HEX_SECRET",
}


def _is_production_env() -> bool:
    import os

    return (os.environ.get("APP_ENV") or os.environ.get("ENV") or "").strip().lower() == "production"


def enforce_production_secret(s) -> None:
    if not _is_production_env():
        return
    key = (getattr(s, "SECRET_KEY", "") or "").strip()
    if key in _INSECURE_DEFAULT_SECRET_KEYS or len(key) < 32:
        raise RuntimeError(
            "SECRET_KEY must be a secure random value of at least 32 characters in production; "
            "the development default is public and must never be used with live data."
        )


enforce_production_secret(settings)