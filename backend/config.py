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
    
    JWT_SECRET: str = os.getenv("JWT_SECRET", "everest-executive-limo-super-secret-jwt-key-2026-production")
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRATION_DAYS: int = 7
    
    CLIENT_URL: str = os.getenv(
        "CLIENT_URL",
        "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173,https://everestexecutivelimo.com,https://www.everestexecutivelimo.com"
    )
    
    SMTP_HOST: str = os.getenv("SMTP_HOST", "smtp.gmail.com")
    SMTP_PORT: int = int(os.getenv("SMTP_PORT", "587"))
    SMTP_USER: str = os.getenv("SMTP_USER", "")
    SMTP_PASS: str = os.getenv("SMTP_PASS", "")
    
    # Payment Provider (Stripe - Configure in production .env)
    STRIPE_SECRET_KEY: str = os.getenv("STRIPE_SECRET_KEY", "")
    STRIPE_PUBLISHABLE_KEY: str = os.getenv("STRIPE_PUBLISHABLE_KEY", "")
    STRIPE_WEBHOOK_SECRET: str = os.getenv("STRIPE_WEBHOOK_SECRET", "")

    PORT: int = int(os.getenv("PORT", "5000"))

    @property
    def allowed_origins(self) -> List[str]:
        if not self.CLIENT_URL:
            return ["http://localhost:5173", "http://127.0.0.1:5173"]
        return [origin.strip() for origin in self.CLIENT_URL.split(",") if origin.strip()]

settings = Settings()
