import json
from fastapi import APIRouter, HTTPException, status, Response, Depends
from typing import Dict, Any, List
from backend.db import fetch_all, fetch_one, execute
from backend.utils.logger import log_activity
from backend.utils.cache import cache

from backend.dependencies import require_admin, require_staff

router = APIRouter(prefix="/pages", tags=["pages"])

@router.get("")
@router.get("/")
async def get_pages(response: Response):
    cached = await cache.get("pages:all")
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
        return cached

    rows = await fetch_all("""
        SELECT id, slug, name, title, meta_description, status, sections, last_updated
        FROM pages_cms
        ORDER BY id ASC;
    """)
    await cache.set("pages:all", rows, ttl_seconds=180)
    response.headers["X-Cache"] = "MISS"
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return rows

@router.get("/{id}")
async def get_page(id: str):
    res = await fetch_one("SELECT * FROM pages_cms WHERE id = $1 OR slug = $1 LIMIT 1;", id)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page not found.")
    return res

async def update_page_handler(id: str, body: Dict[str, Any]):
    current = await fetch_one("SELECT * FROM pages_cms WHERE id = $1 OR slug = $1 LIMIT 1;", id)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page not found.")

    field_map = {
        "name": "name",
        "title": "title",
        "meta_description": "meta_description",
        "status": "status",
        "sections": "sections"
    }

    updates = []
    params = []
    for key, col in field_map.items():
        if key in body and body[key] is not None:
            val = body[key]
            if key == "sections" and isinstance(val, dict):
                val = json.dumps(val)
            params.append(val)
            updates.append(f"{col} = ${len(params)}{'::jsonb' if key == 'sections' else ''}")

    updates.append("last_updated = CURRENT_TIMESTAMP")
    params.append(current["id"])

    update_sql = f"UPDATE pages_cms SET {', '.join(updates)} WHERE id = ${len(params)} RETURNING *;"
    updated = await fetch_one(update_sql, *params)
    await cache.clear_prefix("pages")
    await log_activity("Page Updated", f"CMS updated page: \"{updated['name']}\"")
    return updated

@router.put("/{id}", dependencies=[Depends(require_admin)])
async def put_page(id: str, body: Dict[str, Any]):
    return await update_page_handler(id, body)

@router.patch("/{id}", dependencies=[Depends(require_admin)])
async def patch_page(id: str, body: Dict[str, Any]):
    return await update_page_handler(id, body)
