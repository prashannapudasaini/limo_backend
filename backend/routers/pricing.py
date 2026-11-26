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

@router.post("/calculate")
@router.post("/instant-quote")
async def calculate_instant_quote(data: Dict[str, Any]):
    service_type = data.get("service_type") or "Airport Transportation"
    pickup = (data.get("pickup_location") or data.get("pickup") or "").strip()
    dropoff = (data.get("dropoff_location") or data.get("dropoff") or "").strip()
    airport_code = (data.get("airport_code") or data.get("airport") or "").strip().upper()
    vehicle_key = (data.get("vehicle_type") or data.get("vehicle_preference") or "sedan").lower()
    trip_type = (data.get("trip_type") or "one_way").lower()
    duration_hours = int(data.get("duration_hours") or 3)

    # 1. Check for Airport Transfer base rate
    airport_row = None
    if airport_code:
        airport_row = await fetch_one("SELECT * FROM airports WHERE UPPER(code) = $1 LIMIT 1;", airport_code)
    
    if not airport_row and (pickup or dropoff):
        combined = f"{pickup} {dropoff}".lower()
        if "jfk" in combined:
            airport_row = await fetch_one("SELECT * FROM airports WHERE code = 'JFK' LIMIT 1;")
        elif "lga" in combined or "laguardia" in combined:
            airport_row = await fetch_one("SELECT * FROM airports WHERE code = 'LGA' LIMIT 1;")
        elif "ewr" in combined or "newark" in combined:
            airport_row = await fetch_one("SELECT * FROM airports WHERE code = 'EWR' LIMIT 1;")
        elif "phl" in combined or "philadelphia" in combined:
            airport_row = await fetch_one("SELECT * FROM airports WHERE code = 'PHL' LIMIT 1;")
        elif "bwi" in combined or "baltimore" in combined:
            airport_row = await fetch_one("SELECT * FROM airports WHERE code = 'BWI' LIMIT 1;")
        elif "iad" in combined or "dulles" in combined:
            airport_row = await fetch_one("SELECT * FROM airports WHERE code = 'IAD' LIMIT 1;")
        elif "mdt" in combined or "harrisburg" in combined:
            airport_row = await fetch_one("SELECT * FROM airports WHERE code = 'MDT' LIMIT 1;")

    # Default rates
    if airport_row:
        base_rate = float(airport_row.get("base_rate") or 195.0)
        est_time = airport_row.get("est_time") or "1h 30m"
        est_distance = airport_row.get("est_distance") or "90 mi"
        hub_name = airport_row.get("name")
    else:
        base_rate = 195.0
        est_time = "1h 15m"
        est_distance = "65 mi"
        hub_name = "Regional Executive Transfer"

    # 2. Vehicle multipliers & names
    if "suv" in vehicle_key or "escalade" in vehicle_key:
        vehicle_name = "Executive Luxury SUV (Cadillac Escalade ESV)"
        multiplier = 1.35
        hourly_rate = 145.0
    elif "sprinter" in vehicle_key or "van" in vehicle_key:
        vehicle_name = "Executive Jet Sprinter (Custom Captain Chairs)"
        multiplier = 2.10
        hourly_rate = 225.0
    elif "limousine" in vehicle_key or "stretch" in vehicle_key:
        vehicle_name = "Executive Stretch Limousine"
        multiplier = 1.80
        hourly_rate = 185.0
    else:
        vehicle_name = "Executive Luxury Sedan (Mercedes-Benz S-Class / Lincoln Continental)"
        multiplier = 1.00
        hourly_rate = 115.0

    # 3. Compute final price & line items
    breakdown = []
    if "hourly" in service_type.lower() or trip_type == "hourly":
        total_fare = round(hourly_rate * max(3, duration_hours), 2)
        breakdown.append({
            "label": f"Hourly Chauffeur Service ({max(3, duration_hours)} hrs @ ${hourly_rate:,.0f}/hr)",
            "amount": total_fare,
            "type": "base"
        })
    else:
        tier_markup = round(base_rate * (multiplier - 1.0), 2)
        one_way_total = round(base_rate * multiplier, 2)
        
        breakdown.append({
            "label": f"Standard Hub Transfer Rate ({hub_name})",
            "amount": round(base_rate, 2),
            "type": "base"
        })
        if tier_markup > 0:
            breakdown.append({
                "label": f"Vehicle Class Upgrade ({vehicle_name})",
                "amount": tier_markup,
                "type": "vehicle"
            })
            
        if trip_type == "round_trip":
            round_trip_discount = round(one_way_total * 0.05, 2)
            total_fare = round((one_way_total * 2) - round_trip_discount, 2)
            breakdown.append({
                "label": "Return Transfer Leg",
                "amount": one_way_total,
                "type": "return_leg"
            })
            breakdown.append({
                "label": "Round-Trip Executive Courtesy Discount (-5%)",
                "amount": -round_trip_discount,
                "type": "discount"
            })
        else:
            total_fare = one_way_total

    # Complimentary luxury perks included
    breakdown.append({
        "label": "FlightAware Radar Automated Chauffeur Staging",
        "amount": 0.0,
        "type": "included",
        "detail": "Zero fee"
    })
    breakdown.append({
        "label": "45-Minute Commercial Airport Arrival Grace Period",
        "amount": 0.0,
        "type": "included",
        "detail": "Complimentary"
    })
    breakdown.append({
        "label": "All Port Fees, Highway Tolls & Surcharges Included",
        "amount": 0.0,
        "type": "included",
        "detail": "Guaranteed flat rate • Zero surge"
    })

    return {
        "estimated_total": total_fare,
        "currency": "USD",
        "is_flat_rate": True,
        "base_rate": base_rate,
        "vehicle_name": vehicle_name,
        "service_type": service_type,
        "trip_type": trip_type,
        "est_time": est_time,
        "est_distance": est_distance,
        "hub_name": hub_name,
        "breakdown": breakdown
    }

@router.delete("/{id}")
async def delete_pricing_rule(id: int):
    removed = await fetch_one("DELETE FROM pricing_rules WHERE id = $1 RETURNING *;", id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pricing rule not found.")
    await cache.clear_prefix("pricing")
    await log_activity("Pricing Deleted", f"Removed price rule: \"{removed['title']}\"")
    return {"success": True, "removed": removed}
