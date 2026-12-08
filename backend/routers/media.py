import time
from fastapi import APIRouter, HTTPException, status, Depends
from typing import Dict, Any, List, Optional
from backend.db import fetch_all, fetch_one, execute
from backend.utils.logger import log_activity

from backend.dependencies import require_admin, require_staff

router = APIRouter(prefix="/media", tags=["media"])

@router.get("", dependencies=[Depends(require_staff)])
@router.get("/", dependencies=[Depends(require_staff)])
async def get_media(category: Optional[str] = None, search: Optional[str] = None):
    sql = """
        SELECT id, name, url, category, title, alt, size, format, width, height, created_at
        FROM media
        WHERE 1=1
    """
    params = []
    if category and category != "All":
        params.append(category)
        sql += f" AND LOWER(category) = LOWER(${len(params)})"
    if search:
        params.append(f"%{search.strip()}%")
        sql += f""" AND (
            title ILIKE ${len(params)} OR 
            alt ILIKE ${len(params)} OR 
            name ILIKE ${len(params)}
        )"""

    sql += " ORDER BY created_at DESC;"
    return await fetch_all(sql, *params)

@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
@router.post("/", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
async def create_media(m: Dict[str, Any]):
    med_id = m.get("id") or f"med-{int(time.time() * 1000)}"
    insert_sql = """
        INSERT INTO media (
            id, name, url, category, title, alt, size, format, created_at
        ) VALUES (
            $1, $2, $3, $4, $5, $6, $7, $8,
            CURRENT_TIMESTAMP
        )
        RETURNING *;
    """

    res = await fetch_one(
        insert_sql,
        med_id,
        m.get("name") or f"upload-{int(time.time() * 1000)}.webp",
        m.get("url") or "/images/custom/service-corporate.webp",
        m.get("category") or "General Media",
        m.get("title") or "Executive Media Photograph",
        m.get("alt") or "Everest Executive Limo Photograph",
        m.get("size") or "750 KB",
        m.get("format") or "WEBP"
    )

    await log_activity("Media Uploaded", f"Added photograph: \"{res['name']}\"")
    return res

async def update_media_handler(id: str, m: Dict[str, Any]):
    current = await fetch_one("SELECT * FROM media WHERE id = $1 LIMIT 1;", id)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media photograph not found.")

    field_map = {
        "name": "name", "url": "url", "category": "category",
        "title": "title", "alt": "alt", "size": "size", "format": "format"
    }

    updates = []
    params = []
    for key, col in field_map.items():
        if key in m and m[key] is not None:
            params.append(m[key])
            updates.append(f"{col} = ${len(params)}")

    if not updates:
        return current

    params.append(id)
    update_sql = f"UPDATE media SET {', '.join(updates)} WHERE id = ${len(params)} RETURNING *;"
    updated = await fetch_one(update_sql, *params)
    await log_activity("Media Updated", f"Updated metadata for \"{updated['name']}\"")
    return updated

@router.put("/{id}", dependencies=[Depends(require_admin)])
async def put_media(id: str, m: Dict[str, Any]):
    return await update_media_handler(id, m)

@router.patch("/{id}", dependencies=[Depends(require_admin)])
async def patch_media(id: str, m: Dict[str, Any]):
    return await update_media_handler(id, m)

@router.delete("/{id}", dependencies=[Depends(require_admin)])
async def delete_media(id: str):
    removed = await fetch_one("DELETE FROM media WHERE id = $1 RETURNING *;", id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Media photograph not found.")
    await log_activity("Media Deleted", f"Deleted media: \"{removed['name']}\"")
    return {"success": True, "removed": removed}
