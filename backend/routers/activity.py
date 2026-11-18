from fastapi import APIRouter
from backend.db import fetch_all

router = APIRouter(prefix="/activity", tags=["activity"])

@router.get("")
@router.get("/")
async def get_activity_logs():
    return await fetch_all("""
        SELECT id, user_id, user_email, user_name, action, details, ip_address, user_agent, created_at
        FROM activity_logs
        ORDER BY created_at DESC
        LIMIT 100;
    """)
