from fastapi import Depends, HTTPException, status, Header
from typing import Optional, Dict, Any, Callable
from backend.utils.security import decode_access_token
from datetime import datetime
import asyncpg
from backend.db import fetch_one

# Role groups (user_role_enum: superadmin, manager, dispatcher, chauffeur).
# "manager" is the business Admin role. Chauffeurs have no admin API access.
ADMIN_ROLES = ("superadmin", "manager")
STAFF_ROLES = ("superadmin", "manager", "dispatcher")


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

    payload = decode_access_token(parts[1])
    if not payload or "id" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authorization token."
        )

    try:
        user = await fetch_one(
            "SELECT id, email, full_name, role, status, password_changed_at FROM users WHERE id = $1 AND status = 'active';",
            payload["id"]
        )
    except asyncpg.UndefinedColumnError:
        # Database not yet migrated (003): fall back without the session-revocation check.
        user = await fetch_one(
            "SELECT id, email, full_name, role, status FROM users WHERE id = $1 AND status = 'active';",
            payload["id"]
        )
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account inactive or session expired."
        )

    # A password reset signs out every token issued before it.
    changed = user.pop("password_changed_at", None)
    if changed:
        try:
            changed_ts = datetime.fromisoformat(str(changed)).timestamp()
            if float(payload.get("iat") or 0) < changed_ts - 1:
                raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session expired. Please sign in again.")
        except ValueError:
            pass

    return user


async def get_optional_user(authorization: Optional[str] = Header(None)) -> Optional[Dict[str, Any]]:
    """Return the signed-in user, or None for anonymous/invalid requests (public routes)."""
    if not authorization:
        return None
    try:
        return await get_current_user(authorization)
    except HTTPException:
        return None


def is_staff(user: Optional[Dict[str, Any]]) -> bool:
    return bool(user) and str(user.get("role")) in STAFF_ROLES


def require_roles(*roles: str) -> Callable:
    async def dependency(user: Dict[str, Any] = Depends(get_current_user)) -> Dict[str, Any]:
        if str(user.get("role")) not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to perform this action."
            )
        return user
    return dependency


require_staff = require_roles(*STAFF_ROLES)
require_admin = require_roles(*ADMIN_ROLES)
