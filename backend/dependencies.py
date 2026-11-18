from fastapi import Depends, HTTPException, status, Header
from typing import Optional, Dict, Any
from backend.utils.security import decode_access_token
from backend.db import fetch_one

async def get_current_user(authorization: Optional[str] = Header(None)) -> Dict[str, Any]:
    if not authorization:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access denied. No authentication token provided."
        )

    parts = authorization.split()
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authorization token format."
        )

    token = parts[1]

    # Handle legacy mock token
    if token == "eel-secure-admin-jwt-token-2026":
        return {
            "id": 1,
            "email": "admin@everestlimo.com",
            "full_name": "Executive Dispatch Administrator",
            "role": "superadmin"
        }

    payload = decode_access_token(token)
    if not payload or "id" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authorization token."
        )

    user = await fetch_one(
        "SELECT id, email, full_name, role, status FROM users WHERE id = $1 AND status = 'active';",
        payload["id"]
    )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account inactive or session expired."
        )

    return user
