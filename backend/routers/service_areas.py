from fastapi import APIRouter, HTTPException, status, Response
from typing import Dict, Any, List
from backend.db import fetch_all, fetch_one, execute, fetch_val
from backend.utils.logger import log_activity
from backend.utils.cache import cache

router = APIRouter(prefix="/service-areas", tags=["service-areas"])

@router.get("")
@router.get("/")
async def get_service_areas(response: Response):
    cached = await cache.get("service_areas:all")
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
        return cached

    rows = await fetch_all("""
        SELECT id, key, state, status, description, cities, airports, is_active, display_order,
               created_at, updated_at
        FROM service_areas
        ORDER BY display_order ASC, id ASC;
    """)
    await cache.set("service_areas:all", rows, ttl_seconds=180)
    response.headers["X-Cache"] = "MISS"
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return rows

@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_service_area(sa: Dict[str, Any]):
    next_order = sa.get("display_order")
    if not next_order:
        val = await fetch_val("SELECT COALESCE(MAX(display_order), 0) + 1 FROM service_areas;")
        next_order = int(val) if val else 1

    state = sa.get("state") or "New Territory"
    key = (sa.get("key") or state[:3]).lower().strip()

    insert_sql = """
        INSERT INTO service_areas (
            key, state, status, description, cities, airports, is_active, display_order,
            created_at, updated_at
        ) VALUES (
            $1, $2, $3, $4, $5, $6, $7, $8,
            CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        )
        RETURNING *;
    """

    res = await fetch_one(
        insert_sql,
        key,
        state,
        sa.get("status") or "Active Service Corridor",
        sa.get("description") or "",
        sa.get("cities") if isinstance(sa.get("cities"), list) else [],
        sa.get("airports") if isinstance(sa.get("airports"), list) else [],
        sa.get("is_active", True) is not False,
        int(next_order)
    )

    await cache.clear_prefix("service_areas")
    await log_activity("Service Area Added", f"Added region: {res['state']}")
    return res

@router.get("/{id}")
async def get_service_area(id: str):
    is_numeric = id.isdigit()
    sql = f"SELECT * FROM service_areas WHERE {'id = $1::bigint OR LOWER(key) = LOWER($2)' if is_numeric else 'LOWER(key) = LOWER($1)'} LIMIT 1;"
    params = [int(id), id] if is_numeric else [id]
    res = await fetch_one(sql, *params)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service area not found.")
    return res

async def update_service_area_handler(id: str, sa: Dict[str, Any]):
    is_numeric = id.isdigit()
    check_sql = f"SELECT * FROM service_areas WHERE {'id = $1::bigint OR LOWER(key) = LOWER($2)' if is_numeric else 'LOWER(key) = LOWER($1)'} LIMIT 1;"
    check_params = [int(id), id] if is_numeric else [id]
    current = await fetch_one(check_sql, *check_params)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service area not found.")

    field_map = {
        "key": "key",
        "state": "state",
        "status": "status",
        "description": "description",
        "cities": "cities",
        "airports": "airports",
        "is_active": "is_active",
        "display_order": "display_order"
    }

    updates = []
    params = []
    for key, col in field_map.items():
        if key in sa and sa[key] is not None:
            val = sa[key].lower().strip() if key == "key" else sa[key]
            params.append(val)
            updates.append(f"{col} = ${len(params)}")

    if not updates:
        return current

    updates.append("updated_at = CURRENT_TIMESTAMP")
    params.append(current["id"])

    update_sql = f"UPDATE service_areas SET {', '.join(updates)} WHERE id = ${len(params)} RETURNING *;"
    updated = await fetch_one(update_sql, *params)
    await cache.clear_prefix("service_areas")
    await log_activity("Service Area Updated", f"Updated region: {updated['state']}")
    return updated

@router.put("/{id}")
async def put_service_area(id: str, sa: Dict[str, Any]):
    return await update_service_area_handler(id, sa)

@router.patch("/{id}")
async def patch_service_area(id: str, sa: Dict[str, Any]):
    return await update_service_area_handler(id, sa)

@router.delete("/{id}")
async def delete_service_area(id: str):
    is_numeric = id.isdigit()
    delete_sql = f"DELETE FROM service_areas WHERE {'id = $1::bigint OR LOWER(key) = LOWER($2)' if is_numeric else 'LOWER(key) = LOWER($1)'} RETURNING *;"
    params = [int(id), id] if is_numeric else [id]
    removed = await fetch_one(delete_sql, *params)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Service area not found.")
    await cache.clear_prefix("service_areas")
    await log_activity("Service Area Deleted", f"Removed region: {removed['state']}")
    return {"success": True, "removed": removed}
