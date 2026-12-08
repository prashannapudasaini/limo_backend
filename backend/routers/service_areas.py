import asyncpg
from fastapi import APIRouter, HTTPException, status, Depends
from typing import Dict, Any
from backend.db import fetch_all, fetch_one
from backend.utils.logger import log_activity
from backend.utils.cache import cache
from backend.dependencies import require_admin

router = APIRouter(prefix="/service-areas", tags=["service-areas"])

@router.get("")
@router.get("/")
async def get_service_areas():
    cached = await cache.get("service_areas:all")
    if cached is not None:
        return cached
    # The schema column is display_order; older databases may still have sort_order.
    try:
        rows = await fetch_all("SELECT * FROM service_areas ORDER BY display_order ASC NULLS LAST, id ASC;")
    except asyncpg.UndefinedColumnError:
        rows = await fetch_all("SELECT * FROM service_areas ORDER BY sort_order ASC, id ASC;")
    await cache.set("service_areas:all", rows, ttl_seconds=300)
    return rows

@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
@router.post("/", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
async def create_service_area(area: Dict[str, Any]):
    res = await fetch_one("""
        INSERT INTO service_areas (name, description, is_active, sort_order, created_at, updated_at)
        VALUES ($1, $2, $3, $4, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
        RETURNING *;
    """,
        area.get("name", "New Service Area"),
        area.get("description", ""),
        area.get("is_active", True) is not False,
        int(area.get("sort_order", 0)),
    )
    await cache.clear_prefix("service_areas")
    await log_activity("Service Area Created", f"Added service area: \"{res['name']}\"")
    return res

@router.get("/{id}")
async def get_service_area(id: int):
    res = await fetch_one("SELECT * FROM service_areas WHERE id = $1 LIMIT 1;", id)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service area not found.")
    return res

async def _update(id: int, area: Dict[str, Any]):
    current = await fetch_one("SELECT * FROM service_areas WHERE id = $1 LIMIT 1;", id)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service area not found.")

    field_map = {"name": "name", "description": "description",
                 "is_active": "is_active", "sort_order": "sort_order"}
    updates, params = [], []
    for key, col in field_map.items():
        if key in area and area[key] is not None:
            params.append(area[key])
            updates.append(f"{col} = ${len(params)}")
    if not updates:
        return current
    updates.append("updated_at = CURRENT_TIMESTAMP")
    params.append(id)
    updated = await fetch_one(
        f"UPDATE service_areas SET {', '.join(updates)} WHERE id = ${len(params)} RETURNING *;",
        *params,
    )
    await cache.clear_prefix("service_areas")
    await log_activity("Service Area Updated", f"Updated: \"{updated['name']}\"")
    return updated

@router.put("/{id}", dependencies=[Depends(require_admin)])
async def put_service_area(id: int, area: Dict[str, Any]):
    return await _update(id, area)

@router.patch("/{id}", dependencies=[Depends(require_admin)])
async def patch_service_area(id: int, area: Dict[str, Any]):
    return await _update(id, area)

@router.delete("/{id}", dependencies=[Depends(require_admin)])
async def delete_service_area(id: int):
    removed = await fetch_one("DELETE FROM service_areas WHERE id = $1 RETURNING *;", id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service area not found.")
    await cache.clear_prefix("service_areas")
    await log_activity("Service Area Deleted", f"Removed: \"{removed['name']}\"")
    return {"success": True, "removed": removed}
