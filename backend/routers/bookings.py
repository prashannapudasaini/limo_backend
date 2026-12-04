import random
from datetime import datetime, date as date_type, time as time_type
import json
from fastapi import APIRouter, HTTPException, status, Response, Request
from typing import Optional, Dict, Any

def parse_date(val: Any) -> Optional[date_type]:
    if not val:
        return None
    if isinstance(val, date_type):
        return val
    if isinstance(val, str):
        try:
            return datetime.strptime(val.strip(), "%Y-%m-%d").date()
        except Exception:
            return None
    return None

def parse_time(val: Any) -> Optional[time_type]:
    if not val:
        return None
    if isinstance(val, time_type):
        return val
    if isinstance(val, str):
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                return datetime.strptime(val.strip(), fmt).time()
            except Exception:
                continue
    return None
from backend.db import fetch_all, fetch_one, execute
from backend.utils.logger import log_activity
from backend.utils.email import send_business_notification_email, send_customer_confirmation_email
import asyncio

router = APIRouter(prefix="/bookings", tags=["bookings"])

@router.get("/export")
async def export_bookings_csv():
    rows = await fetch_all("""
        SELECT reference_code, full_name, email, phone, service_type, pickup_location, dropoff_location,
               pickup_date::text AS pickup_date, pickup_time::text AS pickup_time,
               passengers, luggage, vehicle_preference, status, created_at
        FROM bookings 
        ORDER BY created_at DESC;
    """)

    csv_lines = ["Reference Code,Client Name,Email,Phone,Service,Pickup,Destination,Date,Time,Passengers,Luggage,Vehicle,Status,Submitted At"]
    for b in rows:
        pickup = (b.get("pickup_location") or "").replace('"', '""')
        dropoff = (b.get("dropoff_location") or "").replace('"', '""')
        line = f'"{b.get("reference_code")}","{b.get("full_name")}","{b.get("email")}","{b.get("phone")}","{b.get("service_type")}","{pickup}","{dropoff}","{b.get("pickup_date")}","{b.get("pickup_time")}",{b.get("passengers", 1)},{b.get("luggage", 1)},"{b.get("vehicle_preference")}","{b.get("status")}","{b.get("created_at")}"'
        csv_lines.append(line)

    csv_content = "\n".join(csv_lines) + "\n"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="everest_bookings_export.csv"'}
    )

@router.get("")
@router.get("/")
async def get_bookings(
    status: Optional[str] = None,
    date: Optional[str] = None,
    search: Optional[str] = None
):
    sql = """
        SELECT id, uuid, reference_code, status, service_type, trip_type, pickup_location, dropoff_location,
               pickup_date::text AS pickup_date, pickup_time::text AS pickup_time,
               return_date::text AS return_date, return_time::text AS return_time,
               passengers, luggage, vehicle_preference, vehicle_id, airport_code, flight_type, airline, flight_number,
               flight_date::text AS flight_date, flight_time::text AS flight_time,
               meet_greet_type, tablet_name, full_name, email, phone, special_requests, customer_notes,
               booker_name, booker_email, passenger_name, passenger_phone, billing_reference,
               internal_notes, assigned_chauffeur_id, estimated_quote, final_price, currency,
               duration_hours, quote_breakdown, payment_method, payment_status, transportation_fare,
               gratuity_percentage, gratuity_amount, gratuity_method, gratuity_submitted_at, total_charged,
               created_at, updated_at
        FROM bookings
        WHERE 1=1
    """
    params = []
    if status and status != "All":
        params.append(status)
        sql += f" AND LOWER(status::text) = LOWER(${len(params)})"
    if date:
        params.append(date)
        sql += f" AND pickup_date = ${len(params)}::date"
    if search:
        params.append(f"%{search.strip()}%")
        sql += f""" AND (
            reference_code ILIKE ${len(params)} OR 
            full_name ILIKE ${len(params)} OR 
            email ILIKE ${len(params)} OR 
            phone ILIKE ${len(params)} OR 
            pickup_location ILIKE ${len(params)} OR 
            dropoff_location ILIKE ${len(params)}
        )"""

    sql += " ORDER BY created_at DESC;"
    return await fetch_all(sql, *params)

@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_booking(data: Dict[str, Any]):
    req_fields = ["pickup_location", "dropoff_location", "pickup_date", "pickup_time", "full_name", "email", "phone"]
    for f in req_fields:
        if not data.get(f):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Please fill in all required journey and contact details.")

    valid_trip_types = ["one_way", "round_trip", "hourly"]
    trip_type = data.get("trip_type") if data.get("trip_type") in valid_trip_types else "one_way"

    valid_flight_types = ["arrival", "departure"]
    flight_type = data.get("flight_type") if data.get("flight_type") in valid_flight_types else None

    year = datetime.now().year
    ref_code = data.get("reference_code") or f"EEL-{year}-{random.randint(10000, 99999)}"

    quote_breakdown = data.get("quote_breakdown")
    if quote_breakdown and isinstance(quote_breakdown, dict):
        quote_breakdown_json = json.dumps(quote_breakdown)
    else:
        quote_breakdown_json = json.dumps({
            "total": 0.0,
            "base_fare": 0.0,
            "airport_fee": 0.0,
            "meet_greet_fee": 0.0,
            "tolls_estimated": 0.0,
            "chauffeur_gratuity": 0.0
        })

    estimated_val = float(data["estimated_quote"]) if data.get("estimated_quote") is not None else None
    final_val = float(data["final_price"]) if data.get("final_price") is not None else None
    transport_fare = float(data["transportation_fare"]) if data.get("transportation_fare") is not None else (final_val if final_val is not None else estimated_val)
    pay_method = data.get("payment_method") if data.get("payment_method") in ["card", "cash"] else "card"
    pay_status = data.get("payment_status") or "pending"

    insert_sql = """
        INSERT INTO bookings (
            reference_code, status, service_type, trip_type, pickup_location, dropoff_location,
            pickup_date, pickup_time, return_date, return_time, passengers, luggage,
            vehicle_preference, vehicle_id, airport_code, flight_type, airline, flight_number,
            flight_date, flight_time, meet_greet_type, tablet_name, full_name, email, phone,
            special_requests, customer_notes, booker_name, booker_email, passenger_name,
            passenger_phone, billing_reference, internal_notes, estimated_quote, final_price,
            duration_hours, quote_breakdown, payment_method, payment_status, transportation_fare,
            total_charged, created_at, updated_at
        ) VALUES (
            $1, $2, $3, $4, $5, $6,
            $7::date, $8::time, $9::date, $10::time, $11, $12,
            $13, $14, $15, $16, $17, $18,
            $19::date, $20::time, $21, $22, $23, $24, $25,
            $26, $27, $28, $29, $30,
            $31, $32, $33, $34, $35,
            $36, $37::jsonb, $38, $39, $40,
            $41, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        )
        RETURNING 
            id, uuid, reference_code, status, service_type, trip_type, pickup_location, dropoff_location,
            pickup_date::text AS pickup_date, pickup_time::text AS pickup_time,
            return_date::text AS return_date, return_time::text AS return_time,
            passengers, luggage, vehicle_preference, vehicle_id, airport_code, flight_type, airline, flight_number,
            flight_date::text AS flight_date, flight_time::text AS flight_time,
            meet_greet_type, tablet_name, full_name, email, phone, special_requests, customer_notes,
            booker_name, booker_email, passenger_name, passenger_phone, billing_reference,
            internal_notes, assigned_chauffeur_id, estimated_quote, final_price, currency,
            duration_hours, quote_breakdown, payment_method, payment_status, transportation_fare,
            gratuity_percentage, gratuity_amount, gratuity_method, gratuity_submitted_at, total_charged,
            created_at, updated_at;
    """

    res = await fetch_one(
        insert_sql,
        ref_code,
        data.get("status") or "New Request",
        data.get("service_type") or "Airport Transportation",
        trip_type,
        data["pickup_location"].strip(),
        data["dropoff_location"].strip(),
        parse_date(data.get("pickup_date")),
        parse_time(data.get("pickup_time")),
        parse_date(data.get("return_date")),
        parse_time(data.get("return_time")),
        int(data.get("passengers", 1)),
        int(data.get("luggage", 1)),
        data.get("vehicle_preference") or "2025 Lincoln Navigator L (Black Luxury SUV)",
        int(data["vehicle_id"]) if data.get("vehicle_id") else None,
        data["airport_code"].upper() if data.get("airport_code") else None,
        flight_type,
        data.get("airline"),
        data.get("flight_number"),
        parse_date(data.get("flight_date")),
        parse_time(data.get("flight_time")),
        data.get("meet_greet_type") or "baggage_claim",
        data.get("tablet_name"),
        data["full_name"].strip(),
        data["email"].strip().lower(),
        data["phone"].strip(),
        data.get("special_requests") or "",
        data.get("customer_notes") or "",
        data.get("booker_name"),
        data.get("booker_email"),
        data.get("passenger_name"),
        data.get("passenger_phone"),
        data.get("billing_reference"),
        data.get("internal_notes") or "",
        estimated_val,
        final_val,
        int(data.get("duration_hours", 3)),
        quote_breakdown_json,
        pay_method,
        pay_status,
        transport_fare,
        transport_fare
    )

    await log_activity("New Booking Request", f"Client: {res['full_name']} ({res['reference_code']})")
    
    # Non-blocking email dispatch
    asyncio.create_task(send_business_notification_email(res))
    asyncio.create_task(send_customer_confirmation_email(res))

    return res

@router.get("/{id}")
async def get_booking(id: str):
    is_numeric = id.isdigit()
    sql = f"""
        SELECT id, uuid, reference_code, status, service_type, trip_type, pickup_location, dropoff_location,
               pickup_date::text AS pickup_date, pickup_time::text AS pickup_time,
               return_date::text AS return_date, return_time::text AS return_time,
               passengers, luggage, vehicle_preference, vehicle_id, airport_code, flight_type, airline, flight_number,
               flight_date::text AS flight_date, flight_time::text AS flight_time,
               meet_greet_type, tablet_name, full_name, email, phone, special_requests, customer_notes,
               booker_name, booker_email, passenger_name, passenger_phone, billing_reference,
               internal_notes, assigned_chauffeur_id, estimated_quote, final_price, currency,
               duration_hours, quote_breakdown, payment_method, payment_status, transportation_fare,
               gratuity_percentage, gratuity_amount, gratuity_method, gratuity_submitted_at, total_charged,
               created_at, updated_at
        FROM bookings
        WHERE {'id = $1::bigint OR reference_code = $2' if is_numeric else 'reference_code = $1'}
        LIMIT 1;
    """
    params = [int(id), id] if is_numeric else [id]
    res = await fetch_one(sql, *params)
    if not res:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking reservation not found.")
    return res

async def update_booking_handler(id: str, data: Dict[str, Any]):
    is_numeric = id.isdigit()
    check_sql = f"SELECT * FROM bookings WHERE {'id = $1::bigint OR reference_code = $2' if is_numeric else 'reference_code = $1'} LIMIT 1;"
    check_params = [int(id), id] if is_numeric else [id]
    current = await fetch_one(check_sql, *check_params)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking reservation not found.")

    old_status = current.get("status")
    field_map = {
        "status": "status",
        "service_type": "service_type",
        "trip_type": "trip_type",
        "pickup_location": "pickup_location",
        "dropoff_location": "dropoff_location",
        "pickup_date": "pickup_date::date",
        "pickup_time": "pickup_time::time",
        "return_date": "return_date::date",
        "return_time": "return_time::time",
        "passengers": "passengers",
        "luggage": "luggage",
        "vehicle_preference": "vehicle_preference",
        "vehicle_id": "vehicle_id",
        "airport_code": "airport_code",
        "flight_type": "flight_type",
        "airline": "airline",
        "flight_number": "flight_number",
        "flight_date": "flight_date::date",
        "flight_time": "flight_time::time",
        "meet_greet_type": "meet_greet_type",
        "tablet_name": "tablet_name",
        "full_name": "full_name",
        "email": "email",
        "phone": "phone",
        "special_requests": "special_requests",
        "customer_notes": "customer_notes",
        "booker_name": "booker_name",
        "booker_email": "booker_email",
        "passenger_name": "passenger_name",
        "passenger_phone": "passenger_phone",
        "billing_reference": "billing_reference",
        "internal_notes": "internal_notes",
        "assigned_chauffeur_id": "assigned_chauffeur_id",
        "estimated_quote": "estimated_quote",
        "final_price": "final_price",
        "duration_hours": "duration_hours",
        "quote_breakdown": "quote_breakdown::jsonb"
    }

    updates = []
    params = []
    for key, col in field_map.items():
        if key in data and data[key] is not None:
            val = data[key]
            if key in ["pickup_date", "return_date", "flight_date"]:
                val = parse_date(val)
            elif key in ["pickup_time", "return_time", "flight_time"]:
                val = parse_time(val)
            elif key == "quote_breakdown" and isinstance(val, dict):
                val = json.dumps(val)

            params.append(val)
            raw_col = col.split("::")[0]
            updates.append(f"{raw_col} = ${len(params)}")

    updates.append("updated_at = CURRENT_TIMESTAMP")
    params.append(current["id"])

    update_sql = f"""
        UPDATE bookings 
        SET {', '.join(updates)}
        WHERE id = ${len(params)}
        RETURNING 
            id, uuid, reference_code, status, service_type, trip_type, pickup_location, dropoff_location,
            pickup_date::text AS pickup_date, pickup_time::text AS pickup_time,
            return_date::text AS return_date, return_time::text AS return_time,
            passengers, luggage, vehicle_preference, vehicle_id, airport_code, flight_type, airline, flight_number,
            flight_date::text AS flight_date, flight_time::text AS flight_time,
            meet_greet_type, tablet_name, full_name, email, phone, special_requests, customer_notes,
            booker_name, booker_email, passenger_name, passenger_phone, billing_reference,
            internal_notes, assigned_chauffeur_id, estimated_quote, final_price, currency,
            duration_hours, quote_breakdown, created_at, updated_at;
    """

    updated = await fetch_one(update_sql, *params)
    if "status" in data and data["status"] != old_status:
        await log_activity("Booking Status Changed", f"{updated['reference_code']} moved from \"{old_status}\" to \"{data['status']}\"")
    return updated

@router.patch("/{id}")
async def patch_booking(id: str, data: Dict[str, Any]):
    return await update_booking_handler(id, data)

@router.put("/{id}")
async def put_booking(id: str, data: Dict[str, Any]):
    return await update_booking_handler(id, data)

@router.delete("/{id}")
async def delete_booking(id: str):
    is_numeric = id.isdigit()
    delete_sql = f"DELETE FROM bookings WHERE {'id = $1::bigint OR reference_code = $2' if is_numeric else 'reference_code = $1'} RETURNING *;"
    params = [int(id), id] if is_numeric else [id]
    removed = await fetch_one(delete_sql, *params)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking reservation not found.")
    await log_activity("Booking Deleted", f"Removed booking {removed['reference_code']}")
    return {"success": True, "removed": removed}

def _build_receipt_payload(row: Dict[str, Any]) -> Dict[str, Any]:
    transport_fare = float(row.get("transportation_fare") or row.get("final_price") or row.get("estimated_quote") or 0.0)
    gratuity_amt = float(row.get("gratuity_amount") or 0.0)
    gratuity_method = row.get("gratuity_method") or "none"
    card_gratuity = gratuity_amt if gratuity_method == "card" else 0.0
    total_card_charged = round(transport_fare + card_gratuity, 2)
    total_combined = round(transport_fare + gratuity_amt, 2)

    return {
        "reference_code": row.get("reference_code"),
        "full_name": row.get("full_name"),
        "email": row.get("email"),
        "phone": row.get("phone"),
        "service_type": row.get("service_type"),
        "pickup_location": row.get("pickup_location"),
        "dropoff_location": row.get("dropoff_location"),
        "pickup_date": str(row.get("pickup_date") or ""),
        "pickup_time": str(row.get("pickup_time") or ""),
        "vehicle_preference": row.get("vehicle_preference") or "2025 Lincoln Navigator L (Black Luxury SUV)",
        "status": row.get("status"),
        "payment_method": row.get("payment_method") or "card",
        "payment_status": row.get("payment_status") or "pending",
        "transportation_fare": round(transport_fare, 2),
        "gratuity_percentage": float(row.get("gratuity_percentage") or 0.0),
        "gratuity_amount": round(gratuity_amt, 2),
        "gratuity_method": gratuity_method,
        "gratuity_submitted_at": str(row.get("gratuity_submitted_at")) if row.get("gratuity_submitted_at") else None,
        "total_card_charged": total_card_charged,
        "total_combined_receipt": total_combined,
        "currency": row.get("currency") or "USD"
    }

@router.get("/{id}/receipt")
async def get_booking_receipt(id: str):
    is_numeric = id.isdigit()
    sql = f"SELECT * FROM bookings WHERE {'id = $1::bigint OR reference_code = $2' if is_numeric else 'reference_code = $1'} LIMIT 1;"
    params = [int(id), id] if is_numeric else [id]
    row = await fetch_one(sql, *params)
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking reservation not found.")
    return _build_receipt_payload(row)

@router.post("/{id}/gratuity")
async def submit_post_trip_gratuity(id: str, data: Dict[str, Any]):
    is_numeric = id.isdigit()
    sql = f"SELECT * FROM bookings WHERE {'id = $1::bigint OR reference_code = $2' if is_numeric else 'reference_code = $1'} LIMIT 1;"
    params = [int(id), id] if is_numeric else [id]
    current = await fetch_one(sql, *params)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking reservation not found.")

    transport_fare = float(current.get("transportation_fare") or current.get("final_price") or current.get("estimated_quote") or 0.0)
    if data.get("transportation_fare") is not None and transport_fare == 0.0:
        transport_fare = float(data["transportation_fare"])

    gratuity_method = (data.get("gratuity_method") or "none").lower()
    if gratuity_method not in ["none", "card", "cash_to_driver"]:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid gratuity method.")

    payment_method = (data.get("payment_method") or current.get("payment_method") or "card").lower()
    if payment_method not in ["card", "cash"]:
        payment_method = "card"

    gratuity_pct = 0.0
    gratuity_amt = 0.0

    if gratuity_method != "none":
        if data.get("custom_amount") is not None:
            gratuity_amt = max(0.0, round(float(data["custom_amount"]), 2))
            gratuity_pct = round((gratuity_amt / transport_fare) * 100, 2) if transport_fare > 0 else 0.0
        elif data.get("gratuity_percentage") is not None:
            gratuity_pct = max(0.0, float(data["gratuity_percentage"]))
            gratuity_amt = round(transport_fare * (gratuity_pct / 100.0), 2)

    if gratuity_amt == 0.0:
        gratuity_method = "none"
        gratuity_pct = 0.0

    total_card_charged = round(transport_fare + (gratuity_amt if gratuity_method == "card" else 0.0), 2)
    new_payment_status = "paid" if (gratuity_method == "card" or payment_method == "card") else (current.get("payment_status") or "pending")

    updated = await fetch_one(
        """
        UPDATE bookings
        SET transportation_fare = $1,
            gratuity_percentage = $2,
            gratuity_amount = $3,
            gratuity_method = $4,
            payment_method = $5,
            payment_status = $6,
            total_charged = $7,
            gratuity_submitted_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = $8
        RETURNING *;
        """,
        round(transport_fare, 2),
        gratuity_pct,
        gratuity_amt,
        gratuity_method,
        payment_method,
        new_payment_status,
        total_card_charged,
        current["id"]
    )

    await log_activity(
        "Post-Trip Gratuity Recorded",
        f"{updated['reference_code']}: Fare ${transport_fare:.2f}, Driver Gratuity ${gratuity_amt:.2f} ({gratuity_method})"
    )

    return _build_receipt_payload(updated)
