"""Customer accounts: register, verify email, sign in/out, password reset, profile, my bookings."""
import re
import secrets
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from backend.config import settings
from backend.db import execute, fetch_all, fetch_one
from backend.utils import customer_auth as ca
from backend.utils.email import (
    send_customer_account_exists_email,
    send_customer_reset_email,
    send_customer_verification_email,
)
from backend.utils.logger import log_activity
from backend.utils.rate_limiter import get_client_ip, rate_limiter

router = APIRouter(prefix="/customer", tags=["customer-auth"], dependencies=[Depends(ca.csrf_protect)])

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,24}$")
GENERIC_LOGIN_ERROR = "Email or password is incorrect."
VERIFY_TTL_MIN = 15
RESET_TTL_MIN = 30


def _norm_email(value: str) -> str:
    email = (value or "").strip().lower()
    if not EMAIL_RE.match(email) or len(email) > 254:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Enter a valid email address.")
    return email


def _clean_phone(value: Optional[str]) -> Optional[str]:
    phone = re.sub(r"[^0-9+()\-\s.]", "", (value or "").strip())[:40]
    return phone or None


async def _find_customer(email: str) -> Optional[Dict[str, Any]]:
    return await fetch_one("SELECT * FROM customers WHERE lower(email) = $1 LIMIT 1;", email)


async def _send_verification(customer: Dict[str, Any]) -> None:
    code = ca.new_numeric_code()
    await ca.issue_token(customer["id"], "verify_email", code, VERIFY_TTL_MIN)
    await send_customer_verification_email(customer["email"], customer["full_name"], code)


class RegisterIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    email: str = Field(max_length=254)
    phone: Optional[str] = Field(default=None, max_length=40)
    password: str = Field(max_length=ca.PASSWORD_MAX_LENGTH * 4)


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=ca.PASSWORD_MAX_LENGTH * 4)


class VerifyIn(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(min_length=6, max_length=6)


class EmailIn(BaseModel):
    email: str = Field(max_length=254)


class ResetIn(BaseModel):
    email: str = Field(max_length=254)
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(max_length=ca.PASSWORD_MAX_LENGTH * 4)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=ca.PASSWORD_MAX_LENGTH * 4)
    new_password: str = Field(max_length=ca.PASSWORD_MAX_LENGTH * 4)


class ProfileIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    phone: Optional[str] = Field(default=None, max_length=40)


async def _validate_new_password(password: str, email: str, name: str) -> None:
    reason = ca.password_policy_error(password, email, name)
    if not reason and await ca.is_breached_password(password):
        reason = "This password has appeared in a data breach. Please choose a different one."
    if reason:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=reason)


@router.post("/register", status_code=status.HTTP_202_ACCEPTED)
async def register(body: RegisterIn, request: Request):
    """Always answers the same way, so the form cannot be used to find out who has an account."""
    ip = get_client_ip(request)
    await rate_limiter.check(f"cust-register:{ip}", max_requests=8, window_seconds=3600)
    email = _norm_email(body.email)
    name = body.full_name.strip()
    await _validate_new_password(body.password, email, name)
    generic = {"status": "verification_sent", "message": "Check your email for a 6-digit code to finish creating your account."}

    existing = await _find_customer(email)
    if existing and existing.get("email_verified_at"):
        await send_customer_account_exists_email(existing["email"], existing["full_name"], f"{settings.PUBLIC_SITE_URL.rstrip('/')}/login")
        return generic

    pw_hash = ca.hash_password(body.password)
    if existing:
        # An unverified account proves nothing about its owner; the latest sign-up attempt replaces it.
        customer = await fetch_one(
            """UPDATE customers SET full_name = $1, phone = $2, password_hash = $3, password_changed_at = now(), updated_at = now()
               WHERE id = $4 RETURNING *;""",
            name, _clean_phone(body.phone), pw_hash, existing["id"],
        )
        await ca.revoke_all_sessions(existing["id"])
    else:
        customer = await fetch_one(
            """INSERT INTO customers (email, full_name, phone, password_hash) VALUES ($1, $2, $3, $4)
               ON CONFLICT DO NOTHING RETURNING *;""",
            email, name, _clean_phone(body.phone), pw_hash,
        )
        if not customer:  # raced with another registration of the same email
            return generic
    await _send_verification(customer)
    return generic


@router.post("/verify-email")
async def verify_email(body: VerifyIn, request: Request, response: Response):
    ip = get_client_ip(request)
    email = _norm_email(body.email)
    await rate_limiter.check(f"cust-verify:{ip}", max_requests=20, window_seconds=900)
    await rate_limiter.check(f"cust-verify-email:{email}", max_requests=10, window_seconds=900)
    customer = await _find_customer(email)
    ok = bool(customer) and body.code.isdigit() and await ca.consume_token(customer["id"], "verify_email", body.code)
    if not ok:
        await ca.equalise_timing()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That code is wrong or has expired. Request a new code.")
    await execute("UPDATE customers SET email_verified_at = COALESCE(email_verified_at, now()), updated_at = now() WHERE id = $1;", customer["id"])
    await ca.create_session(response, request, customer["id"])
    await log_activity("Customer Verified", f"Customer #{customer['id']} verified their email")
    return {"customer": {**ca._public_customer(customer), "email_verified": True}}


@router.post("/resend-verification", status_code=status.HTTP_202_ACCEPTED)
async def resend_verification(body: EmailIn, request: Request):
    ip = get_client_ip(request)
    email = _norm_email(body.email)
    await rate_limiter.check(f"cust-resend:{ip}", max_requests=6, window_seconds=3600)
    await rate_limiter.check(f"cust-resend-email:{email}", max_requests=3, window_seconds=900)
    customer = await _find_customer(email)
    if customer and not customer.get("email_verified_at"):
        await _send_verification(customer)
    return {"status": "sent_if_needed", "message": "If this email needs verifying, a new code is on its way."}


@router.post("/login")
async def login(body: LoginIn, request: Request, response: Response):
    ip = get_client_ip(request)
    await rate_limiter.check(f"cust-login:{ip}", max_requests=20, window_seconds=900)
    email = (body.email or "").strip().lower()[:254]
    # Per-account throttle applies whether or not the account exists (no enumeration).
    await rate_limiter.check(f"cust-login-email:{email}", max_requests=8, window_seconds=900)

    customer = await _find_customer(email) if EMAIL_RE.match(email) else None
    valid = ca.verify_password(body.password or "", customer["password_hash"] if customer else None)
    if not customer or not valid or customer.get("status") != "active":
        await ca.equalise_timing()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=GENERIC_LOGIN_ERROR)

    await rate_limiter.reset(f"cust-login-email:{email}")
    if ca.needs_rehash(customer["password_hash"]):
        await execute("UPDATE customers SET password_hash = $1 WHERE id = $2;", ca.hash_password(body.password), customer["id"])
    await execute("UPDATE customers SET last_login_at = now() WHERE id = $1;", customer["id"])
    await ca.revoke_session(request)  # never reuse a pre-login session id (fixation)
    await ca.create_session(response, request, customer["id"])
    return {"customer": ca._public_customer(customer)}


@router.post("/logout")
async def logout(request: Request, response: Response):
    await ca.revoke_session(request)
    ca.clear_session_cookie(response)
    return {"status": "signed_out"}


@router.get("/me")
async def me(customer: Dict[str, Any] = Depends(ca.get_current_customer)):
    return {"customer": customer}


@router.patch("/me")
async def update_profile(body: ProfileIn, customer: Dict[str, Any] = Depends(ca.get_current_customer)):
    row = await fetch_one(
        "UPDATE customers SET full_name = $1, phone = $2, updated_at = now() WHERE id = $3 RETURNING *;",
        body.full_name.strip(), _clean_phone(body.phone), customer["id"],
    )
    return {"customer": ca._public_customer(row)}


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(body: EmailIn, request: Request):
    ip = get_client_ip(request)
    email = _norm_email(body.email)
    await rate_limiter.check(f"cust-forgot:{ip}", max_requests=6, window_seconds=3600)
    await rate_limiter.check(f"cust-forgot-email:{email}", max_requests=3, window_seconds=3600)
    customer = await _find_customer(email)
    if customer and customer.get("status") == "active":
        token = secrets.token_urlsafe(32)
        await ca.issue_token(customer["id"], "reset_password", token, RESET_TTL_MIN)
        from urllib.parse import quote
        link = f"{settings.PUBLIC_SITE_URL.rstrip('/')}/reset-password?email={quote(email)}&token={token}"
        await send_customer_reset_email(customer["email"], customer["full_name"], link)
    return {"status": "sent_if_exists", "message": "If an account exists for this email, we sent a link to reset the password."}


@router.post("/reset-password")
async def reset_password(body: ResetIn, request: Request, response: Response):
    ip = get_client_ip(request)
    email = _norm_email(body.email)
    await rate_limiter.check(f"cust-reset:{ip}", max_requests=10, window_seconds=900)
    customer = await _find_customer(email)
    bad = HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="This reset link is invalid or has expired. Request a new one.")
    if not customer:
        await ca.equalise_timing()
        raise bad
    await _validate_new_password(body.password, email, customer["full_name"])
    if not await ca.consume_token(customer["id"], "reset_password", body.token, max_attempts=3):
        await ca.equalise_timing()
        raise bad
    # The emailed link proves the inbox belongs to this person, so the email counts as verified.
    await execute(
        """UPDATE customers SET password_hash = $1, password_changed_at = now(),
           email_verified_at = COALESCE(email_verified_at, now()), updated_at = now() WHERE id = $2;""",
        ca.hash_password(body.password), customer["id"],
    )
    await ca.revoke_all_sessions(customer["id"])
    await ca.create_session(response, request, customer["id"])
    await log_activity("Customer Password Reset", f"Customer #{customer['id']} reset their password")
    fresh = await fetch_one("SELECT * FROM customers WHERE id = $1;", customer["id"])
    return {"customer": ca._public_customer(fresh)}


@router.post("/change-password")
async def change_password(body: ChangePasswordIn, request: Request, response: Response,
                          customer: Dict[str, Any] = Depends(ca.get_current_customer)):
    await rate_limiter.check(f"cust-change:{customer['id']}", max_requests=5, window_seconds=900)
    row = await fetch_one("SELECT * FROM customers WHERE id = $1;", customer["id"])
    if not ca.verify_password(body.current_password, row["password_hash"]):
        await ca.equalise_timing()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Your current password is incorrect.")
    await _validate_new_password(body.new_password, row["email"], row["full_name"])
    await execute(
        "UPDATE customers SET password_hash = $1, password_changed_at = now(), updated_at = now() WHERE id = $2;",
        ca.hash_password(body.new_password), customer["id"],
    )
    await ca.revoke_all_sessions(customer["id"])  # signs out every other device
    await ca.create_session(response, request, customer["id"])
    return {"status": "password_changed"}


@router.get("/bookings")
async def my_bookings(customer: Dict[str, Any] = Depends(ca.get_current_customer)):
    # Bookings made before accounts existed are linked once the verified owner signs in.
    if customer["email_verified"]:
        await execute(
            "UPDATE bookings SET customer_id = $1 WHERE customer_id IS NULL AND lower(email) = lower($2);",
            customer["id"], customer["email"],
        )
    rows = await fetch_all(
        """SELECT reference_code, status, service_type, trip_type, pickup_location, dropoff_location,
                  pickup_date::text AS pickup_date, pickup_time::text AS pickup_time, passengers, vehicle_preference,
                  estimated_quote, final_price, transportation_fare, payment_method, payment_status,
                  zelle_reported_at, created_at
           FROM bookings WHERE customer_id = $1 ORDER BY pickup_date DESC, pickup_time DESC LIMIT 100;""",
        customer["id"],
    )
    return {"bookings": rows}
