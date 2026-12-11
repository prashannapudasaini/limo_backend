import hashlib
import os
from typing import List
from pydantic_settings import BaseSettings
from dotenv import load_dotenv

load_dotenv()

class Settings(BaseSettings):
    PGHOST: str = os.getenv("PGHOST", "localhost")
    PGPORT: int = int(os.getenv("PGPORT", "5432"))
    PGDATABASE: str = os.getenv("PGDATABASE", "everest_limo")
    PGUSER: str = os.getenv("PGUSER", "postgres")
    PGPASSWORD: str = os.getenv("PGPASSWORD", "root")
    
    JWT_SECRET: str = os.getenv("JWT_SECRET", "")
    JWT_ALGORITHM: str = "HS256"
    # Admin sessions last one working day (was 7 days).
    JWT_EXPIRATION_HOURS: int = int(os.getenv("JWT_EXPIRATION_HOURS", "12"))

    # "production" turns off /docs and /redoc.
    ENVIRONMENT: str = os.getenv("ENVIRONMENT", "development")
    # Base URL used in emailed links (password reset).
    PUBLIC_SITE_URL: str = os.getenv("PUBLIC_SITE_URL", "https://rideeverest.com")
    # "Today", "this month" and the calendar follow the business's local time.
    BUSINESS_TZ: str = os.getenv("BUSINESS_TZ", "America/New_York")
    # Only these peers may set the client IP via X-Real-IP / X-Forwarded-For (Nginx on the same host).
    TRUSTED_PROXIES: str = os.getenv("TRUSTED_PROXIES", "127.0.0.1,::1")
    
    CLIENT_URL: str = os.getenv(
        "CLIENT_URL",
        "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173,https://everestexecutivelimo.com,https://www.everestexecutivelimo.com"
    )
    
    # Where new-booking and contact-form notifications are delivered.
    # Set BUSINESS_NOTIFY_EMAIL in the server .env to the business inbox.
    BUSINESS_NOTIFY_EMAIL: str = os.getenv("BUSINESS_NOTIFY_EMAIL") or "202322abl@gmail.com"

    SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASS: str = os.getenv("SMTP_PASS", "")
    
    # Payment Provider (Stripe - Configure in production .env)
    STRIPE_SECRET_KEY: str = os.getenv("STRIPE_SECRET_KEY", "")
    STRIPE_PUBLISHABLE_KEY: str = os.getenv("STRIPE_PUBLISHABLE_KEY", "")
    STRIPE_WEBHOOK_SECRET: str = os.getenv("STRIPE_WEBHOOK_SECRET", "")

    PORT: int = int(os.getenv("PORT", "5000"))

    # Customer accounts and sessions (OWASP session management / NIST SP 800-63B).
    CUSTOMER_PASSWORD_MIN_LENGTH: int = int(os.getenv("CUSTOMER_PASSWORD_MIN_LENGTH", "12"))
    CUSTOMER_SESSION_IDLE_MINUTES: int = int(os.getenv("CUSTOMER_SESSION_IDLE_MINUTES", "60"))
    CUSTOMER_SESSION_ABSOLUTE_HOURS: int = int(os.getenv("CUSTOMER_SESSION_ABSOLUTE_HOURS", "24"))
    CHECK_BREACHED_PASSWORDS: bool = os.getenv("CHECK_BREACHED_PASSWORDS", "true").lower() == "true"

    # Zelle: customers pay from their own bank app; staff confirm receipt. No Zelle API exists.
    ZELLE_ENABLED: bool = os.getenv("ZELLE_ENABLED", "true").lower() == "true"
    ZELLE_DEMO_MODE: bool = os.getenv("ZELLE_DEMO_MODE", "true").lower() == "true"
    ZELLE_RECIPIENT: str = os.getenv("ZELLE_RECIPIENT", "")
    ZELLE_RECIPIENT_NAME: str = os.getenv("ZELLE_RECIPIENT_NAME", "Everest Executive Limo LLC")

    @property
    def is_production(self) -> bool:
        return self.ENVIRONMENT.strip().lower() == "production"

    @property
    def trusted_proxies(self) -> List[str]:
        return [p.strip() for p in self.TRUSTED_PROXIES.split(",") if p.strip()]

    @property
    def allowed_origins(self) -> List[str]:
        if not self.CLIENT_URL:
            return ["http://localhost:5173", "http://127.0.0.1:5173"]
        return [origin.strip() for origin in self.CLIENT_URL.split(",") if origin.strip()]

# SHA-256 fingerprints of JWT secrets that have been published in this project's
# public repositories (old defaults). They are stored as hashes so the values are
# not repeated here. Any of them, a missing secret, or a short one is refused.
_PUBLISHED_JWT_SECRET_SHA256 = {
    "51a412a40447dd5eefea998dde59134714718213866534118795e8335d785aec",
    "ccbeb8cf3c41790e2beea00bac46623e5f05184ec811e63165e843e13230030b",
}
_MIN_JWT_SECRET_LENGTH = 32


def validate_jwt_secret(secret: str) -> None:
    """Refuse to start with a missing, short or publicly known JWT secret."""
    value = (secret or "").strip()
    if not value:
        raise RuntimeError(
            "JWT_SECRET is not set. Generate one with: "
            "python -c \"import secrets; print(secrets.token_urlsafe(64))\" and add it to .env"
        )
    if hashlib.sha256(value.encode("utf-8")).hexdigest() in _PUBLISHED_JWT_SECRET_SHA256:
        raise RuntimeError(
            "JWT_SECRET is a publicly known default and must be rotated before the server can start."
        )
    if len(value) < _MIN_JWT_SECRET_LENGTH:
        raise RuntimeError(
            f"JWT_SECRET must be at least {_MIN_JWT_SECRET_LENGTH} characters long."
        )


settings = Settings()
validate_jwt_secret(settings.JWT_SECRET)
