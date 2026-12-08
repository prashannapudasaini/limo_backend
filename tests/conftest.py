"""
Pytest configuration and shared fixtures for Phase 1 security tests.
Uses FastAPI TestClient with mocked DB and a fresh JWT secret.
"""
import os
import pytest
import secrets
import jwt
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, patch, MagicMock

# Set env vars BEFORE importing backend modules so config picks them up
TEST_JWT_SECRET = secrets.token_urlsafe(64)
os.environ.setdefault("JWT_SECRET", TEST_JWT_SECRET)
os.environ.setdefault("PGHOST", "localhost")
os.environ.setdefault("PGDATABASE", "test_limo")
os.environ.setdefault("PGUSER", "postgres")
os.environ.setdefault("PGPASSWORD", "postgres")

from fastapi.testclient import TestClient


@pytest.fixture(scope="session")
def jwt_secret():
    return TEST_JWT_SECRET


def _make_token(role: str, secret: str, exp_days: int = 7) -> str:
    exp = datetime.now(timezone.utc) + timedelta(days=exp_days)
    return jwt.encode(
        {"sub": "1", "email": "test@example.com", "role": role, "exp": exp},
        secret,
        algorithm="HS256",
    )


@pytest.fixture(scope="session")
def admin_token(jwt_secret):
    return _make_token("manager", jwt_secret)


@pytest.fixture(scope="session")
def superadmin_token(jwt_secret):
    return _make_token("superadmin", jwt_secret)


@pytest.fixture(scope="session")
def dispatcher_token(jwt_secret):
    return _make_token("dispatcher", jwt_secret)


@pytest.fixture(scope="session")
def expired_token(jwt_secret):
    exp = datetime.now(timezone.utc) - timedelta(hours=1)
    return jwt.encode(
        {"sub": "1", "email": "test@example.com", "role": "manager", "exp": exp},
        jwt_secret,
        algorithm="HS256",
    )


@pytest.fixture(scope="session")
def backdoor_token():
    """The old hardcoded backdoor token that must be rejected."""
    return "everest-internal-service-token-2024"


@pytest.fixture(scope="session")
def app():
    """Create the FastAPI app with DB lifecycle mocked out."""
    async def _noop_init():
        import backend.db as db_module
        mock_pool = MagicMock()
        mock_conn = AsyncMock()
        mock_pool.acquire.return_value.__aenter__ = AsyncMock(return_value=mock_conn)
        mock_pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
        mock_conn.fetch = AsyncMock(return_value=[])
        mock_conn.fetchrow = AsyncMock(return_value=None)
        mock_conn.fetchval = AsyncMock(return_value=None)
        mock_conn.execute = AsyncMock(return_value="OK")
        db_module.pool = mock_pool

    async def _noop_close():
        pass

    with patch("backend.db.init_db_pool", _noop_init), \
         patch("backend.db.close_db_pool", _noop_close):
        from backend.main import app as fastapi_app
        yield fastapi_app


@pytest.fixture(scope="session")
def client(app):
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
