from fastapi import APIRouter, Depends
from backend.db import fetch_all

from backend.dependencies import require_admin, require_staff

router = APIRouter(prefix="/activity", tags=["activity"])

@router.get("", dependencies=[Depends(require_staff)])
@router.get("/", dependencies=[Depends(require_staff)])
async def get_activity_logs():
    return await fetch_all("""
        SELECT id, user_id, user_email, user_name, action, details, ip_address, user_agent, created_at
        FROM activity_logs
        ORDER BY created_at DESC
        LIMIT 100;
    """)
