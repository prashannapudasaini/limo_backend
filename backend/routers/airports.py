from fastapi import APIRouter, HTTPException, status, Response, Depends
from typing import Dict, Any, List
from backend.db import fetch_all, fetch_one, execute, fetch_val
from backend.utils.logger import log_activity
from backend.utils.cache import cache

from backend.dependencies import require_admin, require_staff

router = APIRouter(prefix="/airports", tags=["airports"])

def format_airport(a: Dict[str, Any]) -> Dict[str, Any]:
    if not a:
        return a
    a["hubType"] = a.get("hub_type") or "Commercial & FBO Gateway"
    a["serviceDetails"] = a.get("service_details") or ""
    a["pickupInfo"] = a.get("pickup_info") or ""
    a["dropoffInfo"] = a.get("dropoff_info") or ""
    return a

@router.get("")
@router.get("/")
async def get_airports(response: Response):
    cached = await cache.get("airports:all")
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
        return cached

    rows = await fetch_all("""
        SELECT id, code, name, city, hub_type, base_rate, est_time, est_distance,
               service_details, pickup_info, dropoff_info, image, is_active, display_order,
               created_at, updated_at
        FROM airports
        ORDER BY display_order ASC, id ASC;
    """)
    formatted = [format_airport(r) for r in rows]
    await cache.set("airports:all", formatted, ttl_seconds=180)
    response.headers["X-Cache"] = "MISS"
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return formatted

@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
@router.post("/", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
async def create_airport(a: Dict[str, Any]):
    next_order = a.get("display_order")
    if not next_order:
        val = await fetch_val("SELECT COALESCE(MAX(display_order), 0) + 1 FROM airports;")
        next_order = int(val) if val else 1

    code = (a.get("code") or "XYZ").upper().strip()
    insert_sql = """
        INSERT INTO airports (
            code, name, city, hub_type, base_rate, est_time, est_distance,
            service_details, pickup_info, dropoff_info, image, is_active, display_order,
            created_at, updated_at
        ) VALUES (
            $1, $2, $3, $4, $5, $6, $7,
            $8, $9, $10, $11, $12, $13,
            CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        )
        RETURNING *;
    """

    res = await fetch_one(
        insert_sql,
        code,
        a.get("name") or "Regional Airport",
        a.get("city") or "Harrisburg, PA",
        a.get("hubType") or a.get("hub_type") or "Commercial & Private FBO",
        float(a["base_rate"]) if a.get("base_rate") is not None else 195.0,
        a.get("est_time"),
        a.get("est_distance"),
        a.get("serviceDetails") or a.get("service_details") or "",
        a.get("pickupInfo") or a.get("pickup_info") or "Curbside or baggage claim meet & greet.",
        a.get("dropoffInfo") or a.get("dropoff_info") or "Departures terminal door unloading.",
        a.get("image") or "/images/custom/service-airport.webp",
        a.get("is_active", True) is not False,
        int(next_order)
    )

    formatted = format_airport(res)
    await cache.clear_prefix("airports")
    await log_activity("Airport Added", f"Added airport: {formatted['code']} ({formatted['name']})")
    return formatted

@router.get("/{id}")
async def get_airport(id: str):
    is_numeric = id.isdigit()
    sql = f"SELECT * FROM airports WHERE {'id = $1::bigint OR UPPER(code) = UPPER($2)' if is_numeric else 'UPPER(code) = UPPER($1)'} LIMIT 1;"
    params = [int(id), id] if is_numeric else [id]
    res = await fetch_one(sql, *params)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Airport not found.")
    return format_airport(res)

async def update_airport_handler(id: str, a: Dict[str, Any]):
    is_numeric = id.isdigit()
    check_sql = f"SELECT * FROM airports WHERE {'id = $1::bigint OR UPPER(code) = UPPER($2)' if is_numeric else 'UPPER(code) = UPPER($1)'} LIMIT 1;"
    check_params = [int(id), id] if is_numeric else [id]
    current = await fetch_one(check_sql, *check_params)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Airport not found.")

    field_map = {
        "code": "code", "name": "name", "city": "city",
        "hubType": "hub_type", "hub_type": "hub_type",
        "base_rate": "base_rate", "est_time": "est_time", "est_distance": "est_distance",
        "serviceDetails": "service_details", "service_details": "service_details",
        "pickupInfo": "pickup_info", "pickup_info": "pickup_info",
        "dropoffInfo": "dropoff_info", "dropoff_info": "dropoff_info",
        "image": "image", "is_active": "is_active", "display_order": "display_order"
    }

    updates = []
    params = []
    for key, col in field_map.items():
        if key in a and a[key] is not None:
            val = a[key].upper().strip() if key == "code" else a[key]
            params.append(val)
            updates.append(f"{col} = ${len(params)}")

    if not updates:
        return format_airport(current)

    updates.append("updated_at = CURRENT_TIMESTAMP")
    params.append(current["id"])

    update_sql = f"UPDATE airports SET {', '.join(updates)} WHERE id = ${len(params)} RETURNING *;"
    updated = await fetch_one(update_sql, *params)
    formatted = format_airport(updated)
    await cache.clear_prefix("airports")
    await log_activity("Airport Updated", f"Updated airport: {formatted['code']}")
    return formatted

@router.put("/{id}", dependencies=[Depends(require_admin)])
async def put_airport(id: str, a: Dict[str, Any]):
    return await update_airport_handler(id, a)

@router.patch("/{id}", dependencies=[Depends(require_admin)])
async def patch_airport(id: str, a: Dict[str, Any]):
    return await update_airport_handler(id, a)

@router.delete("/{id}", dependencies=[Depends(require_admin)])
async def delete_airport(id: str):
    is_numeric = id.isdigit()
    delete_sql = f"DELETE FROM airports WHERE {'id = $1::bigint OR UPPER(code) = UPPER($2)' if is_numeric else 'UPPER(code) = UPPER($1)'} RETURNING *;"
    params = [int(id), id] if is_numeric else [id]
    removed = await fetch_one(delete_sql, *params)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Airport not found.")
    formatted = format_airport(removed)
    await cache.clear_prefix("airports")
    await log_activity("Airport Deleted", f"Deleted airport: {formatted['code']}")
    return {"success": True, "removed": formatted}
