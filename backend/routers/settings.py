import json
from fastapi import APIRouter, HTTPException, status, Response, Depends
from typing import Dict, Any
from backend.db import fetch_one, execute
from backend.utils.logger import log_activity
from backend.utils.cache import cache

from backend.dependencies import require_admin, require_staff

router = APIRouter(prefix="/settings", tags=["settings"])

@router.get("")
@router.get("/")
async def get_settings(response: Response):
    cached = await cache.get("settings:singleton")
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
        return cached

    res = await fetch_one("SELECT * FROM settings WHERE id = 1 LIMIT 1;")
    data = res or {}
    await cache.set("settings:singleton", data, ttl_seconds=180)
    response.headers["X-Cache"] = "MISS"
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return data

async def update_settings_handler(s: Dict[str, Any]):
    current = await fetch_one("SELECT * FROM settings WHERE id = 1 LIMIT 1;")
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Settings record not found.")

    field_map = {
        "company_name": "company_name", "phone": "phone", "email": "email",
        "dispatch_email": "dispatch_email", "address": "address",
        "business_hours": "business_hours", "logo_url": "logo_url",
        "social_links": "social_links", "seo": "seo", "notifications": "notifications"
    }

    updates = []
    params = []
    for key, col in field_map.items():
        if key in s and s[key] is not None:
            val = s[key]
            if key in ["social_links", "seo", "notifications"] and isinstance(val, dict):
                val = json.dumps(val)
            params.append(val)
            updates.append(f"{col} = ${len(params)}{'::jsonb' if key in ['social_links', 'seo', 'notifications'] else ''}")

    if not updates:
        return current

    updates.append("updated_at = CURRENT_TIMESTAMP")
    update_sql = f"UPDATE settings SET {', '.join(updates)} WHERE id = 1 RETURNING *;"
    updated = await fetch_one(update_sql, *params)
    await cache.clear_prefix("settings")
    await log_activity("Settings Updated", "Company contact and SEO settings modified")
    return updated

@router.put("", dependencies=[Depends(require_admin)])
@router.put("/", dependencies=[Depends(require_admin)])
async def put_settings(s: Dict[str, Any]):
    return await update_settings_handler(s)

@router.patch("", dependencies=[Depends(require_admin)])
@router.patch("/", dependencies=[Depends(require_admin)])
async def patch_settings(s: Dict[str, Any]):
    return await update_settings_handler(s)
