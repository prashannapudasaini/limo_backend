from fastapi import APIRouter, HTTPException, status, Response
from typing import Dict, Any, List
from backend.db import fetch_all, fetch_one, execute
from backend.utils.logger import log_activity
from backend.utils.cache import cache

router = APIRouter(prefix="/pricing", tags=["pricing"])

@router.get("")
@router.get("/")
async def get_pricing(response: Response):
    cached = await cache.get("pricing:all")
    if cached is not None:
        response.headers["X-Cache"] = "HIT"
        response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
        return cached

    rows = await fetch_all("""
        SELECT id, item_type, item_id, title, origin_city, destination_hub,
               base_rate, hourly_rate, minimum_hours, display_text, custom_quote_note,
               is_visible, created_at, updated_at
        FROM pricing_rules
        ORDER BY id ASC;
    """)
    await cache.set("pricing:all", rows, ttl_seconds=180)
    response.headers["X-Cache"] = "MISS"
    response.headers["Cache-Control"] = "public, max-age=60, stale-while-revalidate=300"
    return rows

@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_pricing_rule(p: Dict[str, Any]):
    insert_sql = """
        INSERT INTO pricing_rules (
            item_type, item_id, title, origin_city, destination_hub,
            base_rate, hourly_rate, minimum_hours, display_text, custom_quote_note,
            is_visible, created_at, updated_at
        ) VALUES (
            $1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11,
            CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        )
        RETURNING *;
    """

    res = await fetch_one(
        insert_sql,
        p.get("item_type") or "vehicle",
        str(p["item_id"]) if p.get("item_id") else None,
        p.get("title") or "Custom Price Schedule",
        p.get("origin_city"),
        p.get("destination_hub"),
        float(p["base_rate"]) if p.get("base_rate") is not None else None,
        float(p["hourly_rate"]) if p.get("hourly_rate") is not None else None,
        int(p.get("minimum_hours", 3)),
        p.get("display_text") or "Contact for quote",
        p.get("custom_quote_note") or "",
        p.get("is_visible", True) is not False
    )

    await cache.clear_prefix("pricing")
    await log_activity("Pricing Created", f"Added price rule: \"{res['title']}\"")
    return res

@router.get("/{id}")
async def get_pricing_rule(id: int):
    res = await fetch_one("SELECT * FROM pricing_rules WHERE id = $1 LIMIT 1;", id)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pricing rule not found.")
    return res

async def update_pricing_handler(id: int, p: Dict[str, Any]):
    current = await fetch_one("SELECT * FROM pricing_rules WHERE id = $1 LIMIT 1;", id)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pricing rule not found.")

    field_map = {
        "item_type": "item_type",
        "item_id": "item_id",
        "title": "title",
        "origin_city": "origin_city",
        "destination_hub": "destination_hub",
        "base_rate": "base_rate",
        "hourly_rate": "hourly_rate",
        "minimum_hours": "minimum_hours",
        "display_text": "display_text",
        "custom_quote_note": "custom_quote_note",
        "is_visible": "is_visible"
    }

    updates = []
    params = []
    for key, col in field_map.items():
        if key in p and p[key] is not None:
            params.append(p[key])
            updates.append(f"{col} = ${len(params)}")

    if not updates:
        return current

    updates.append("updated_at = CURRENT_TIMESTAMP")
    params.append(id)

    update_sql = f"UPDATE pricing_rules SET {', '.join(updates)} WHERE id = ${len(params)} RETURNING *;"
    updated = await fetch_one(update_sql, *params)
    await cache.clear_prefix("pricing")
    await log_activity("Pricing Updated", f"Updated pricing for: \"{updated['title']}\"")
    return updated

@router.put("/{id}")
async def put_pricing_rule(id: int, p: Dict[str, Any]):
    return await update_pricing_handler(id, p)

@router.patch("/{id}")
async def patch_pricing_rule(id: int, p: Dict[str, Any]):
    return await update_pricing_handler(id, p)

@router.delete("/{id}")
async def delete_pricing_rule(id: int):
    removed = await fetch_one("DELETE FROM pricing_rules WHERE id = $1 RETURNING *;", id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pricing rule not found.")
    await cache.clear_prefix("pricing")
    await log_activity("Pricing Deleted", f"Removed price rule: \"{removed['title']}\"")
    return {"success": True, "removed": removed}
