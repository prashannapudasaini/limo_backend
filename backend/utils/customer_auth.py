"""
Customer authentication: passwords, server-side sessions, one-time codes and CSRF checks.

Design (OWASP Session Management + Authentication cheat sheets, NIST SP 800-63B):
- Passwords hashed with Argon2id; length-based policy (no composition rules), common and
  breached passwords rejected (Have I Been Pwned k-anonymity range API, fails open).
- Sessions are random 256-bit tokens kept server-side (only their SHA-256 is stored), sent in an
  HttpOnly, Secure, SameSite=Lax cookie; a new session is issued at every login; idle and absolute
  timeouts are enforced on the server; logout and password changes revoke sessions.
- State-changing requests that rely on the cookie must come from an allowed Origin and carry the
  X-Requested-With header, which a cross-site form cannot send.
- One-time codes/tokens are stored hashed, expire quickly, are single use and attempt-limited.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response, status

from backend.config import settings
from backend.db import execute, fetch_one

_ph = PasswordHasher()  # Argon2id with library defaults (OWASP-recommended parameters)
_DUMMY_HASH = _ph.hash("timing-equaliser-not-a-real-password")

PASSWORD_MAX_LENGTH = 128
CSRF_HEADER = "x-requested-with"

# Short local deny-list; the breach check covers the long tail.
_COMMON_PASSWORDS = {
    "password", "password123", "123456789012", "qwertyuiopas", "letmein12345", "iloveyou1234",
    "welcome12345", "admin1234567", "passwordpassword", "111111111111", "abc123456789",
    "everestlimo123", "everestexecutive", "limousine123", "qwerty123456", "123456123456",
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


# ------------------------------------------------------------------ passwords
def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password: str, password_hash: Optional[str]) -> bool:
    """Constant-work verification; runs a dummy check when no hash exists."""
    try:
        return _ph.verify(password_hash or _DUMMY_HASH, password) and bool(password_hash)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    try:
        return _ph.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def password_policy_error(password: str, email: str = "", full_name: str = "") -> Optional[str]:
    """Return a user-facing reason the password is not acceptable, or None."""
    pw = password or ""
    min_len = settings.CUSTOMER_PASSWORD_MIN_LENGTH
    if len(pw) < min_len:
        return f"Use at least {min_len} characters. A short phrase of a few words works well."
    if len(pw) > PASSWORD_MAX_LENGTH:
        return f"Use no more than {PASSWORD_MAX_LENGTH} characters."
    low = pw.lower()
    if low in _COMMON_PASSWORDS or len(set(pw)) <= 2:
        return "This password is too common. Choose something harder to guess."
    local = (email or "").split("@")[0].lower()
    if local and len(local) >= 4 and local in low:
        return "Do not include your email address in your password."
    return None


async def is_breached_password(password: str) -> bool:
    """k-anonymity check against Have I Been Pwned. Only the first 5 hash characters leave the server."""
    if not settings.CHECK_BREACHED_PASSWORDS:
        return False
    digest = hashlib.sha1(password.encode("utf-8")).hexdigest().upper()  # noqa: S324 (HIBP protocol)
    prefix, suffix = digest[:5], digest[5:]
    try:
        async with httpx.AsyncClient(timeout=3.0) as client:
            r = await client.get(
                f"https://api.pwnedpasswords.com/range/{prefix}", headers={"Add-Padding": "true"}
            )
        if r.status_code != 200:
            return False
        for line in r.text.splitlines():
            h, _, count = line.partition(":")
            if h.strip() == suffix and int(count or 0) > 0:
                return True
    except Exception:
        return False  # fail open: availability of sign-up must not depend on a third party
    return False


# ------------------------------------------------------------------ one-time codes and tokens
def new_numeric_code(digits: int = 6) -> str:
    return "".join(secrets.choice("0123456789") for _ in range(digits))


def token_hash(customer_id: int, purpose: str, secret_value: str) -> str:
    """Bind the stored hash to the customer and purpose so a code cannot be replayed elsewhere."""
    key = (settings.JWT_SECRET or "dev").encode("utf-8")
    return hmac.new(key, f"{customer_id}:{purpose}:{secret_value}".encode("utf-8"), hashlib.sha256).hexdigest()


async def issue_token(customer_id: int, purpose: str, secret_value: str, ttl_minutes: int) -> None:
    # Only the newest token of a purpose is valid.
    await execute(
        "UPDATE customer_tokens SET used_at = now() WHERE customer_id = $1 AND purpose = $2 AND used_at IS NULL;",
        customer_id, purpose,
    )
    await execute(
        """INSERT INTO customer_tokens (customer_id, purpose, token_hash, expires_at)
           VALUES ($1, $2, $3, now() + make_interval(mins => $4));""",
        customer_id, purpose, token_hash(customer_id, purpose, secret_value), ttl_minutes,
    )


async def consume_token(customer_id: int, purpose: str, secret_value: str, max_attempts: int = 5) -> bool:
    row = await fetch_one(
        """SELECT id, token_hash, attempts FROM customer_tokens
           WHERE customer_id = $1 AND purpose = $2 AND used_at IS NULL AND expires_at > now()
           ORDER BY created_at DESC LIMIT 1;""",
        customer_id, purpose,
    )
    if not row or int(row["attempts"]) >= max_attempts:
        return False
    if not hmac.compare_digest(row["token_hash"], token_hash(customer_id, purpose, secret_value or "")):
        await execute("UPDATE customer_tokens SET attempts = attempts + 1 WHERE id = $1;", row["id"])
        return False
    claimed = await fetch_one(
        "UPDATE customer_tokens SET used_at = now() WHERE id = $1 AND used_at IS NULL RETURNING id;", row["id"]
    )
    return bool(claimed)


# ------------------------------------------------------------------ sessions
def cookie_name() -> str:
    # The __Host- prefix forces Secure, Path=/ and no Domain, so subdomains cannot set or read it.
    return "__Host-everest_session" if settings.is_production else "everest_session"


def _client_ip(request: Request) -> str:
    from backend.utils.rate_limiter import get_client_ip
    return get_client_ip(request)


async def create_session(response: Response, request: Request, customer_id: int) -> None:
    token = secrets.token_urlsafe(32)  # 256 bits
    absolute = settings.CUSTOMER_SESSION_ABSOLUTE_HOURS
    await execute(
        """INSERT INTO customer_sessions (token_hash, customer_id, expires_at, ip, user_agent)
           VALUES ($1, $2, now() + make_interval(hours => $3), $4, $5);""",
        sha256_hex(token), customer_id, absolute, _client_ip(request)[:64],
        (request.headers.get("user-agent") or "")[:300],
    )
    # Housekeeping: drop this customer's dead sessions.
    await execute(
        "DELETE FROM customer_sessions WHERE customer_id = $1 AND (expires_at < now() OR revoked_at IS NOT NULL);",
        customer_id,
    )
    response.set_cookie(
        key=cookie_name(),
        value=token,
        max_age=absolute * 3600,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(cookie_name(), path="/", secure=settings.is_production, httponly=True, samesite="lax")


async def revoke_session(request: Request) -> None:
    token = request.cookies.get(cookie_name())
    if token:
        await execute(
            "UPDATE customer_sessions SET revoked_at = now() WHERE token_hash = $1 AND revoked_at IS NULL;",
            sha256_hex(token),
        )


async def revoke_all_sessions(customer_id: int) -> None:
    await execute(
        "UPDATE customer_sessions SET revoked_at = now() WHERE customer_id = $1 AND revoked_at IS NULL;",
        customer_id,
    )


def _public_customer(row: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "email": row["email"],
        "full_name": row["full_name"],
        "phone": row.get("phone"),
        "email_verified": row.get("email_verified_at") is not None,
    }


async def get_optional_customer(request: Request) -> Optional[Dict[str, Any]]:
    token = request.cookies.get(cookie_name())
    if not token or len(token) > 200:
        return None
    idle = settings.CUSTOMER_SESSION_IDLE_MINUTES
    row = await fetch_one(
        """UPDATE customer_sessions s SET last_seen_at = now()
           FROM customers c
           WHERE s.token_hash = $1 AND s.customer_id = c.id
             AND s.revoked_at IS NULL AND s.expires_at > now()
             AND s.last_seen_at > now() - make_interval(mins => $2)
             AND s.created_at >= c.password_changed_at - interval '1 second'
             AND c.status = 'active'
           RETURNING c.id, c.email, c.full_name, c.phone, c.email_verified_at;""",
        sha256_hex(token), idle,
    )
    return _public_customer(row) if row else None


async def get_current_customer(customer: Optional[Dict[str, Any]] = Depends(get_optional_customer)) -> Dict[str, Any]:
    if not customer:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please sign in to continue.")
    return customer


async def require_verified_customer(customer: Dict[str, Any] = Depends(get_current_customer)) -> Dict[str, Any]:
    if not customer["email_verified"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email address before booking or paying.",
        )
    return customer


# ------------------------------------------------------------------ CSRF
def _origin_allowed(value: str) -> bool:
    value = (value or "").rstrip("/")
    return any(value == o.rstrip("/") for o in settings.allowed_origins)


async def csrf_protect(request: Request) -> None:
    """Defence in depth on top of SameSite=Lax for cookie-authenticated state changes."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    if (request.headers.get(CSRF_HEADER) or "").lower() != "xmlhttprequest":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Request blocked.")
    origin = request.headers.get("origin")
    if origin and not _origin_allowed(origin):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Request blocked.")


async def equalise_timing() -> None:
    """Small random delay on auth failures to blunt timing and brute-force probing."""
    await asyncio.sleep(0.05 + secrets.randbelow(100) / 1000)
