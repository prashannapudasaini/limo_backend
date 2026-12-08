from fastapi import APIRouter, HTTPException, status, Response, Depends
from typing import Dict, Any, List
from backend.db import fetch_all, fetch_one, execute, fetch_val
from backend.utils.logger import log_activity
from backend.utils.cache import cache

from backend.dependencies import require_admin, require_staff

router = APIRouter(prefix="/fleet", tags=["fleet"])

@router.get("")
@router.get("/")
async def get_fleet(response: Response):
    cached = await cache.get("fleet:all")
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
        return cached

    rows = await fetch_all("""
        SELECT id, name, subtitle, category, passengers, luggage, base_rate, hourly_rate,
               price_display, image, gallery, description, features, amenities, legroom,
               noise_level, tagline, featured, is_active, display_order, created_at, updated_at
        FROM fleet
        ORDER BY display_order ASC, id ASC;
    """)
    await cache.set("fleet:all", rows, ttl_seconds=180)
    response.headers["X-Cache"] = "MISS"
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return rows

@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
@router.post("/", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_admin)])
async def create_fleet_vehicle(f: Dict[str, Any]):
    next_order = f.get("display_order")
    if not next_order:
        val = await fetch_val("SELECT COALESCE(MAX(display_order), 0) + 1 FROM fleet;")
        next_order = int(val) if val else 1

    insert_sql = """
        INSERT INTO fleet (
            name, subtitle, category, passengers, luggage, base_rate, hourly_rate,
            price_display, image, gallery, description, features, amenities, legroom,
            noise_level, tagline, featured, is_active, display_order, created_at, updated_at
        ) VALUES (
            $1, $2, $3, $4, $5, $6, $7,
            $8, $9, $10, $11, $12, $13, $14,
            $15, $16, $17, $18, $19, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        )
        RETURNING *;
    """

    res = await fetch_one(
        insert_sql,
        f.get("name") or "New Executive Vehicle",
        f.get("subtitle") or "",
        f.get("category") or "Executive Sedan",
        int(f.get("passengers", 3)),
        int(f.get("luggage", 3)),
        float(f["base_rate"]) if f.get("base_rate") is not None else 195.0,
        float(f["hourly_rate"]) if f.get("hourly_rate") is not None else 115.0,
        f.get("price_display") or "Contact for quote",
        f.get("image") or "/images/custom/fleet-sedan.webp",
        f.get("gallery") if isinstance(f.get("gallery"), list) else [f.get("image") or "/images/custom/fleet-sedan.webp"],
        f.get("description") or "",
        f.get("features") if isinstance(f.get("features"), list) else [],
        f.get("amenities") if isinstance(f.get("amenities"), list) else [],
        f.get("legroom") or "Extended rear executive legroom",
        f.get("noise_level") or "Acoustic glass whisper-quiet",
        f.get("tagline") or "Peak Executive Comfort",
        bool(f.get("featured", False)),
        f.get("is_active", True) is not False,
        int(next_order)
    )

    await cache.clear_prefix("fleet")
    await log_activity("Fleet Added", f"Added vehicle: \"{res['name']}\"")
    return res

@router.get("/{id}")
async def get_fleet_vehicle(id: int):
    res = await fetch_one("SELECT * FROM fleet WHERE id = $1 LIMIT 1;", id)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vehicle not found.")
    return res

async def update_fleet_handler(id: int, f: Dict[str, Any]):
    current = await fetch_one("SELECT * FROM fleet WHERE id = $1 LIMIT 1;", id)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vehicle not found.")

    field_map = {
        "name": "name", "subtitle": "subtitle", "category": "category",
        "passengers": "passengers", "luggage": "luggage",
        "base_rate": "base_rate", "hourly_rate": "hourly_rate",
        "price_display": "price_display", "image": "image", "gallery": "gallery",
        "description": "description", "features": "features", "amenities": "amenities",
        "legroom": "legroom", "noise_level": "noise_level", "tagline": "tagline",
        "featured": "featured", "is_active": "is_active", "display_order": "display_order"
    }

    updates = []
    params = []
    for key, col in field_map.items():
        if key in f and f[key] is not None:
            params.append(f[key])
            updates.append(f"{col} = ${len(params)}")

    if not updates:
        return current

    updates.append("updated_at = CURRENT_TIMESTAMP")
    params.append(id)

    update_sql = f"UPDATE fleet SET {', '.join(updates)} WHERE id = ${len(params)} RETURNING *;"
    updated = await fetch_one(update_sql, *params)
    await cache.clear_prefix("fleet")
    await log_activity("Fleet Updated", f"Updated vehicle: \"{updated['name']}\"")
    return updated

@router.put("/{id}", dependencies=[Depends(require_admin)])
async def put_fleet_vehicle(id: int, f: Dict[str, Any]):
    return await update_fleet_handler(id, f)

@router.patch("/{id}", dependencies=[Depends(require_admin)])
async def patch_fleet_vehicle(id: int, f: Dict[str, Any]):
    return await update_fleet_handler(id, f)

@router.delete("/{id}", dependencies=[Depends(require_admin)])
async def delete_fleet_vehicle(id: int):
    removed = await fetch_one("DELETE FROM fleet WHERE id = $1 RETURNING *;", id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Vehicle not found.")
    await cache.clear_prefix("fleet")
    await log_activity("Fleet Deleted", f"Removed vehicle: \"{removed['name']}\"")
    return {"success": True, "removed": removed}
