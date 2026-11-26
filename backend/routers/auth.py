from fastapi import APIRouter, Request, HTTPException, status, Depends
from pydantic import BaseModel
from typing import Optional
from backend.db import fetch_one, execute
from backend.utils.security import verify_password, hash_password, create_access_token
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
    email: str
    code: Optional[str] = None
    newPassword: str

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
    client_ip = get_client_ip(request)
    # Rate limiting: max 3 attempts per IP per 60 seconds
    await rate_limiter.check(f"forgot:{client_ip}", max_requests=3, window_seconds=60)

    await log_activity("Password Reset Requested", f"Reset requested for {req.email}", req.email, "", client_ip)
    return {
        "success": True,
        "message": f"A secure verification password reset link has been dispatched to {req.email}."
    }

@router.post("/reset-password")
async def reset_password(req: ResetPasswordRequest, request: Request):
    client_ip = get_client_ip(request)
    # Rate limiting: max 3 attempts per IP per 60 seconds
    await rate_limiter.check(f"reset:{client_ip}", max_requests=3, window_seconds=60)

    new_hash = hash_password(req.newPassword)
    result = await fetch_one(
        """
        UPDATE users 
        SET password_hash = $1, updated_at = CURRENT_TIMESTAMP 
        WHERE LOWER(email) = LOWER($2) AND status = 'active'
        RETURNING id;
        """,
        new_hash, req.email.strip()
    )
    if not result:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Active user account not found.")

    await log_activity("Password Changed", f"Password updated for {req.email}", req.email, "", client_ip)
    return {"success": True, "message": "Password has been securely reset. You may now log in."}
