import asyncio
import hashlib
import secrets
from fastapi import APIRouter, Request, HTTPException, status, Depends
from pydantic import BaseModel, Field
from backend.config import settings
from backend.db import fetch_one, execute
from backend.utils.email import send_password_reset_email
from backend.utils.security import verify_password, create_access_token, hash_password
from backend.utils.logger import log_activity
from backend.utils.rate_limiter import rate_limiter, get_client_ip
from backend.dependencies import get_current_user

router = APIRouter(prefix="/auth", tags=["auth"])

class LoginRequest(BaseModel):
    email: str
    password: str

class ForgotPasswordRequest(BaseModel):
    email: str

class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=12, max_length=200)


RESET_TTL_MINUTES = 15
GENERIC_RESET_REPLY = {
    "success": True,
    "message": "If that email belongs to an active admin account, a reset link is on its way. It expires in 15 minutes.",
}


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

@router.post("/login")
async def login(req: LoginRequest, request: Request):
    client_ip = get_client_ip(request)
    
    # Rate limiting: max 5 login attempts per IP per 60 seconds
    await rate_limiter.check(f"login:{client_ip}", max_requests=5, window_seconds=60)

    email_clean = req.email.strip().lower()

    user = await fetch_one(
        "SELECT id, email, password_hash, full_name, role, status FROM users WHERE LOWER(email) = $1 AND status = 'active';",
        email_clean
    )

    if not user:
        await log_activity("Failed Login Attempt", f"User not found: {req.email}", req.email, "Unknown", client_ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid administrator email or password.")

    is_valid = verify_password(req.password, user["password_hash"])
    if not is_valid:
        await log_activity("Failed Login Attempt", f"Invalid password for: {req.email}", req.email, user["full_name"], client_ip)
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid administrator email or password.")

    # Successful login: reset failed counter for IP
    await rate_limiter.reset(f"login:{client_ip}")

    await execute("UPDATE users SET last_login = CURRENT_TIMESTAMP WHERE id = $1;", user["id"])
    token = create_access_token({"id": user["id"], "email": user["email"], "role": user["role"]})
    await log_activity("Admin Login", f"Successful login for {user['email']}", user["email"], user["full_name"], client_ip)

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user["id"],
            "email": user["email"],
            "full_name": user["full_name"],
            "role": user["role"]
        }
    }

@router.post("/logout")
async def logout():
    await log_activity("Admin Logout", "Administrator signed out")
    return {"success": True, "message": "Logged out successfully"}

@router.get("/me")
async def get_me(current_user: dict = Depends(get_current_user)):
    return {
        "id": current_user["id"],
        "email": current_user["email"],
        "full_name": current_user["full_name"],
        "role": current_user["role"]
    }

@router.post("/forgot-password")
async def forgot_password(req: ForgotPasswordRequest, request: Request):
    """
    Emails a single-use reset link. The reply is identical whether or not the account
    exists, so it can't be used to discover admin emails. Only a SHA-256 hash of the
    token is stored; the link expires after 15 minutes.
    """
    client_ip = get_client_ip(request)
    await rate_limiter.check(f"forgot:{client_ip}", max_requests=3, window_seconds=300)
    email_clean = (req.email or "").strip().lower()
    await rate_limiter.check(f"forgot-email:{email_clean}", max_requests=3, window_seconds=3600)

    user = await fetch_one(
        "SELECT id, email, full_name FROM users WHERE LOWER(email) = $1 AND status = 'active';",
        email_clean,
    )
    if user:
        token = secrets.token_urlsafe(32)
        await execute(
            f"""
            UPDATE users SET password_reset_token = $1,
                             password_reset_expires = now() + interval '{RESET_TTL_MINUTES} minutes'
            WHERE id = $2;
            """,
            _token_hash(token), user["id"],
        )
        link = f"{settings.PUBLIC_SITE_URL.rstrip('/')}/admin/reset-password?token={token}"
        # Sent in the background so the response time is the same whether or not the account exists.
        asyncio.create_task(send_password_reset_email(user["email"], user["full_name"], link))
        await log_activity("Password Reset Requested", "Reset link emailed", user["email"], user["full_name"], client_ip)
    else:
        await log_activity("Password Reset Requested", "No active account for submitted email", "", "", client_ip)
    return GENERIC_RESET_REPLY


@router.post("/reset-password")
async def reset_password(req: ResetPasswordRequest, request: Request):
    """Consumes a reset token: single use, 15-minute expiry, signs out every other session."""
    client_ip = get_client_ip(request)
    await rate_limiter.check(f"reset:{client_ip}", max_requests=5, window_seconds=300)

    user = await fetch_one(
        """
        UPDATE users
        SET password_hash = $2,
            password_reset_token = NULL,
            password_reset_expires = NULL,
            password_changed_at = now()
        WHERE password_reset_token = $1
          AND password_reset_expires > now()
          AND status = 'active'
        RETURNING id, email, full_name;
        """,
        _token_hash(req.token), hash_password(req.new_password),
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This reset link is invalid or has expired. Request a new one from the sign-in page.",
        )
    await log_activity("Password Reset Completed", "Password changed via emailed link", user["email"], user["full_name"], client_ip)
    return {"success": True, "message": "Password changed. Sign in with your new password."}
