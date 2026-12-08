import re
from fastapi import APIRouter, HTTPException, status, Response, Depends
from typing import Dict, Any, List
from backend.db import fetch_all, fetch_one, execute, fetch_val
from backend.utils.logger import log_activity
from backend.utils.cache import cache

from backend.dependencies import require_admin, require_staff

router = APIRouter(prefix="/services", tags=["services"])

def format_service(s: Dict[str, Any]) -> Dict[str, Any]:
    if not s:
        return s
    s["serviceParam"] = s.get("service_param") or s.get("title") or ""
    return s

@router.get("")
@router.get("/")
async def get_services(response: Response):
    cached = await cache.get("services:all")
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
        return cached

    rows = await fetch_all("""
        SELECT id, slug, title, service_param, category, price_display, hourly_rate,
               description, benefits, image, featured, is_active, display_order, created_at, updated_at
        FROM services
        ORDER BY display_order ASC, id ASC;
    """)
    formatted = [format_service(r) for r in rows]
    await cache.set("services:all", formatted, ttl_seconds=180)
    response.headers["X-Cache"] = "MISS"
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return formatted

@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
@router.post("/", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
async def create_service(s: Dict[str, Any]):
    next_order = s.get("display_order")
    if not next_order:
        val = await fetch_val("SELECT COALESCE(MAX(display_order), 0) + 1 FROM services;")
        next_order = int(val) if val else 1

    title = s.get("title") or "New Executive Service"
    slug = s.get("slug") or re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    service_param = s.get("serviceParam") or s.get("service_param") or title

    insert_sql = """
        INSERT INTO services (
            slug, title, service_param, category, price_display, hourly_rate,
            description, benefits, image, featured, is_active, display_order, created_at, updated_at
        ) VALUES (
            $1, $2, $3, $4, $5, $6,
            $7, $8, $9, $10, $11, $12, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        )
        RETURNING *;
    """

    res = await fetch_one(
        insert_sql,
        slug,
        title,
        service_param,
        s.get("category") or "Executive",
        s.get("price_display") or "Contact for quote",
        float(s["hourly_rate"]) if s.get("hourly_rate") is not None else None,
        s.get("description") or "",
        s.get("benefits") if isinstance(s.get("benefits"), list) else [],
        s.get("image") or "/images/custom/service-airport.webp",
        bool(s.get("featured", False)),
        s.get("is_active", True) is not False,
        int(next_order)
    )

    formatted = format_service(res)
    await cache.clear_prefix("services")
    await log_activity("Service Created", f"Added service: \"{formatted['title']}\"")
    return formatted

@router.get("/{id}")
async def get_service(id: str):
    is_numeric = id.isdigit()
    sql = f"SELECT * FROM services WHERE {'id = $1::bigint OR slug = $2' if is_numeric else 'slug = $1'} LIMIT 1;"
    params = [int(id), id] if is_numeric else [id]
    res = await fetch_one(sql, *params)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found.")
    return format_service(res)

async def update_service_handler(id: str, s: Dict[str, Any]):
    is_numeric = id.isdigit()
    check_sql = f"SELECT * FROM services WHERE {'id = $1::bigint OR slug = $2' if is_numeric else 'slug = $1'} LIMIT 1;"
    check_params = [int(id), id] if is_numeric else [id]
    current = await fetch_one(check_sql, *check_params)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found.")

    field_map = {
        "slug": "slug", "title": "title", "serviceParam": "service_param",
        "service_param": "service_param", "category": "category",
        "price_display": "price_display", "hourly_rate": "hourly_rate",
        "description": "description", "benefits": "benefits", "image": "image",
        "featured": "featured", "is_active": "is_active", "display_order": "display_order"
    }

    updates = []
    params = []
    for key, col in field_map.items():
        if key in s and s[key] is not None:
            params.append(s[key])
            updates.append(f"{col} = ${len(params)}")

    if not updates:
        return format_service(current)

    updates.append("updated_at = CURRENT_TIMESTAMP")
    params.append(current["id"])

    update_sql = f"UPDATE services SET {', '.join(updates)} WHERE id = ${len(params)} RETURNING *;"
    updated = await fetch_one(update_sql, *params)
    formatted = format_service(updated)
    await cache.clear_prefix("services")
    await log_activity("Service Updated", f"Updated service: \"{formatted['title']}\"")
    return formatted

@router.put("/{id}", dependencies=[Depends(require_admin)])
async def put_service(id: str, s: Dict[str, Any]):
    return await update_service_handler(id, s)

@router.patch("/{id}", dependencies=[Depends(require_admin)])
async def patch_service(id: str, s: Dict[str, Any]):
    return await update_service_handler(id, s)

@router.delete("/{id}", dependencies=[Depends(require_admin)])
async def delete_service(id: str):
    is_numeric = id.isdigit()
    delete_sql = f"DELETE FROM services WHERE {'id = $1::bigint OR slug = $2' if is_numeric else 'slug = $1'} RETURNING *;"
    params = [int(id), id] if is_numeric else [id]
    removed = await fetch_one(delete_sql, *params)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service not found.")
    formatted = format_service(removed)
    await cache.clear_prefix("services")
    await log_activity("Service Deleted", f"Removed service: \"{formatted['title']}\"")
    return {"success": True, "removed": formatted}
