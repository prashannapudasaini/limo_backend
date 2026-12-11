import time
from datetime import datetime, date as date_type, time as time_type
import json
from fastapi import APIRouter, HTTPException, status, Response, Request, Depends
from typing import Optional, Dict, Any
import asyncpg
from backend.dependencies import get_optional_user, is_staff, require_admin, require_staff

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
from backend.utils.gratuity_checkout import create_gratuity_session
from backend.utils.logger import log_activity
from backend.utils.email import send_business_notification_email, send_customer_confirmation_email
from backend.utils.notifications import notify, NEW_BOOKING, GRATUITY
from backend.utils.references import generate_reference_code
from backend.utils.rate_limiter import rate_limiter, get_client_ip
from backend.routers.pricing import calculate_instant_quote
from backend.utils.customer_auth import get_optional_customer, csrf_protect
import asyncio

# Fields a public (anonymous) caller may see for a booking looked up by its
# reference code. Never includes contact details, internal notes or staff data.
PUBLIC_BOOKING_FIELDS = (
    "reference_code", "status", "service_type", "trip_type",
    "pickup_location", "dropoff_location", "pickup_date", "pickup_time",
    "return_date", "return_time", "passengers", "luggage", "vehicle_preference",
    "full_name", "estimated_quote", "final_price", "transportation_fare", "currency",
    "payment_method", "payment_status", "gratuity_submitted_at",
)


def _public_booking_view(row: Dict[str, Any]) -> Dict[str, Any]:
    return {k: row.get(k) for k in PUBLIC_BOOKING_FIELDS}


def _csv_cell(value: Any) -> str:
    """Quote a CSV cell and neutralise spreadsheet formulas (=, +, -, @)."""
    text = "" if value is None else str(value)
    if text[:1] in ("=", "+", "-", "@", "\t", "\r"):
        text = "'" + text
    return '"' + text.replace('"', '""') + '"'

router = APIRouter(prefix="/bookings", tags=["bookings"])

@router.get("/export", dependencies=[Depends(require_admin)])
async def export_bookings_csv():
    rows = await fetch_all("""
        SELECT reference_code, full_name, email, phone, service_type, pickup_location, dropoff_location,
               pickup_date::text AS pickup_date, pickup_time::text AS pickup_time,
               passengers, luggage, vehicle_preference, status, created_at
        FROM bookings 
        ORDER BY created_at DESC;
    """)

    csv_lines = ["Reference Code,Client Name,Email,Phone,Service,Pickup,Destination,Date,Time,Passengers,Luggage,Vehicle,Status,Submitted At"]
    cols = ("reference_code", "full_name", "email", "phone", "service_type", "pickup_location",
            "dropoff_location", "pickup_date", "pickup_time", "passengers", "luggage",
            "vehicle_preference", "status", "created_at")
    for b in rows:
        csv_lines.append(",".join(_csv_cell(b.get(c)) for c in cols))

    csv_content = "\n".join(csv_lines) + "\n"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="everest_bookings_export.csv"'}
    )

@router.get("", dependencies=[Depends(require_staff)])
@router.get("/", dependencies=[Depends(require_staff)])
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
               billable_hours, garage_travel_charge, tolls_amount, parking_amount, additional_fees, payment_reference,
               gratuity_percentage, gratuity_amount, gratuity_method, gratuity_submitted_at, total_charged,
               zelle_confirmation, zelle_reported_at, customer_id, created_at, updated_at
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


async def load_booking_for(ref: str, user: Optional[Dict[str, Any]], customer: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Staff see any booking. A customer sees only their own; everyone else gets 404 or 401."""
    staff = is_staff(user)
    is_numeric = ref.isdigit()
    if not staff and not customer:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please sign in to view this booking.")
    if is_numeric and not staff:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking reservation not found.")
    sql = f"SELECT * FROM bookings WHERE {'id = $1::bigint OR reference_code = $2' if is_numeric else 'reference_code = $1'} LIMIT 1;"
    row = await fetch_one(sql, *([int(ref), ref] if is_numeric else [ref]))
    if not row:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking reservation not found.")
    if staff:
        return row
    owner = row.get("customer_id")
    if owner is None and customer.get("email_verified") and str(row.get("email") or "").lower() == customer["email"].lower():
        # Booking made before accounts existed: link it to its verified owner.
        await execute("UPDATE bookings SET customer_id = $1 WHERE id = $2 AND customer_id IS NULL;", customer["id"], row["id"])
        owner = customer["id"]
    if owner != customer["id"]:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking reservation not found.")
    return row


async def _server_quote_for_public_booking(data: Dict[str, Any], trip_type: str) -> Optional[Dict[str, Any]]:
    """
    Price a public booking with the same server logic the quote widget uses.
    The booking form may have quoted with or without the explicit airport code
    (depending on pickup mode), so both legitimate server quotes are computed.
    If the client's displayed total matches one of them, that one is used;
    otherwise the server falls back to the airport-code quote. Client numbers
    are only ever used to choose between server-computed prices.
    """
    hourly = trip_type == "hourly" or "hourly" in str(data.get("service_type") or "").lower()
    base = {
        "service_type": data.get("service_type") or "Airport Transportation",
        "trip_type": trip_type,
        "pickup_location": data.get("pickup_location") or "",
        "dropoff_location": data.get("dropoff_location") or "",
        "vehicle_type": "suv",
        "duration_hours": data.get("duration_hours") or 3,
    }
    candidates = []
    try:
        if data.get("airport_code") and not hourly:
            candidates.append(await calculate_instant_quote({**base, "airport_code": data.get("airport_code")}))
        candidates.append(await calculate_instant_quote({**base, "airport_code": ""}))
    except Exception:
        return None
    try:
        claimed = float(data.get("estimated_quote"))
    except (TypeError, ValueError):
        claimed = None
    if claimed is not None:
        for quote in candidates:
            if abs(float(quote.get("estimated_total") or 0) - claimed) < 0.01:
                return quote
    return candidates[0] if candidates else None

@router.post("", status_code=status.HTTP_201_CREATED)
@router.post("/", status_code=status.HTTP_201_CREATED)
async def create_booking(data: Dict[str, Any], request: Request, user: Optional[Dict[str, Any]] = Depends(get_optional_user),
                         customer: Optional[Dict[str, Any]] = Depends(get_optional_customer)):
    if not is_staff(user):
        # Customers must be signed in with a verified email to book.
        await csrf_protect(request)
        if not customer:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Please sign in or create an account to book.")
        if not customer["email_verified"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Please verify your email address before booking.")
    req_fields = ["pickup_location", "dropoff_location", "pickup_date", "pickup_time", "full_name", "email", "phone"]
    for f in req_fields:
        if not data.get(f):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Please fill in all required journey and contact details.")

    valid_trip_types = ["one_way", "round_trip", "hourly"]
    trip_type = data.get("trip_type") if data.get("trip_type") in valid_trip_types else "one_way"

    valid_flight_types = ["arrival", "departure"]
    flight_type = data.get("flight_type") if data.get("flight_type") in valid_flight_types else None

    staff_request = is_staff(user)
    if not staff_request:
        # Public submissions: limit volume per client IP.
        await rate_limiter.check(f"booking:{get_client_ip(request)}", max_requests=5, window_seconds=600)

    pay_method = data.get("payment_method") if data.get("payment_method") in ["card", "cash", "zelle"] else "card"

    if staff_request:
        # Admin manual booking: staff may set prices, status and payment state (audit logged below).
        quote_breakdown = data.get("quote_breakdown")
        quote_breakdown_json = json.dumps(quote_breakdown if isinstance(quote_breakdown, dict) else {
            "total": 0.0, "base_fare": 0.0, "airport_fee": 0.0,
            "meet_greet_fee": 0.0, "tolls_estimated": 0.0, "chauffeur_gratuity": 0.0
        })
        estimated_val = float(data["estimated_quote"]) if data.get("estimated_quote") is not None else None
        final_val = float(data["final_price"]) if data.get("final_price") is not None else None
        transport_fare = float(data["transportation_fare"]) if data.get("transportation_fare") is not None else (final_val if final_val is not None else estimated_val)
        pay_status = data.get("payment_status") or "pending"
        booking_status = data.get("status") or "New Request"
        internal_notes = data.get("internal_notes") or ""
    else:
        # Public submissions: never trust client-supplied money, status or staff fields.
        server_quote = await _server_quote_for_public_booking(data, trip_type)
        if "stretch" in str(data.get("vehicle_preference") or "").lower():
            # The stretch limousine is priced per event by staff; the SUV formula does not apply.
            server_quote = {"custom_quote": True, "vehicle": "stretch_limousine"}
        estimated_val = server_quote.get("estimated_total") if server_quote else None
        final_val = None
        transport_fare = estimated_val
        quote_breakdown_json = json.dumps(server_quote or {})
        pay_status = "pending"
        booking_status = "New Request"
        internal_notes = ""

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

    insert_args = [
        None,  # reference_code, generated below
        booking_status,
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
        internal_notes,
        estimated_val,
        final_val,
        int(data.get("duration_hours", 3)),
        quote_breakdown_json,
        pay_method,
        pay_status,
        transport_fare,
        transport_fare
    ]

    # Reference codes are generated only on the server; client values are ignored.
    res = None
    for _ in range(5):
        insert_args[0] = generate_reference_code()
        try:
            res = await fetch_one(insert_sql, *insert_args)
            break
        except asyncpg.UniqueViolationError:
            continue
    if res is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Unable to allocate a booking reference. Please try again.")

    if not staff_request and customer:
        await execute("UPDATE bookings SET customer_id = $1 WHERE id = $2;", customer["id"], res["id"])
        res["customer_id"] = customer["id"]

    if staff_request:
        await log_activity(
            "Manual Booking Created",
            f"{res['reference_code']} created by staff (fare {transport_fare}, status {booking_status}, payment {pay_status})",
            user.get("email"), user.get("full_name")
        )
    await log_activity("New Booking Request", f"Client: {res['full_name']} ({res['reference_code']})")

    # Customer requests notify the admin team; bookings staff enter themselves do not.
    if not staff_request:
        await notify(
            NEW_BOOKING,
            f"New request from {res['full_name']}",
            event_key=f"booking:{res['id']}:created",
            body=f"{res.get('service_type') or 'Trip'} · {res.get('pickup_date')} · {res['reference_code']}",
            entity_type="booking",
            entity_id=res["id"],
            link="/admin/bookings?status=New%20Request",
        )
    
    # Non-blocking email dispatch
    asyncio.create_task(send_business_notification_email(res))
    asyncio.create_task(send_customer_confirmation_email(res))

    return res

@router.get("/{id}")
async def get_booking(id: str, user: Optional[Dict[str, Any]] = Depends(get_optional_user),
                      customer: Optional[Dict[str, Any]] = Depends(get_optional_customer)):
    res = await load_booking_for(id, user, customer)
    for k in ("pickup_date", "return_date", "flight_date", "pickup_time", "return_time", "flight_time"):
        if res.get(k) is not None:
            res[k] = str(res[k])
    return res if is_staff(user) else _public_booking_view(res)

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
        "transportation_fare": "transportation_fare",
        "billable_hours": "billable_hours",
        "garage_travel_charge": "garage_travel_charge",
        "tolls_amount": "tolls_amount",
        "parking_amount": "parking_amount",
        "additional_fees": "additional_fees",
        "payment_method": "payment_method",
        "payment_status": "payment_status",
        "payment_reference": "payment_reference",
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
async def patch_booking(id: str, data: Dict[str, Any], current_user: dict = Depends(require_staff)):
    return await update_booking_handler(id, data)

@router.put("/{id}")
async def put_booking(id: str, data: Dict[str, Any], current_user: dict = Depends(require_staff)):
    return await update_booking_handler(id, data)

@router.delete("/{id}")
async def delete_booking(id: str, current_user: dict = Depends(require_admin)):
    is_numeric = id.isdigit()
    delete_sql = f"DELETE FROM bookings WHERE {'id = $1::bigint OR reference_code = $2' if is_numeric else 'reference_code = $1'} RETURNING *;"
    params = [int(id), id] if is_numeric else [id]
    removed = await fetch_one(delete_sql, *params)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking reservation not found.")
    await log_activity("Booking Deleted", f"Removed booking {removed['reference_code']}")
    return {"success": True, "removed": removed}

def _build_receipt_payload(row: Dict[str, Any], gratuity_row: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    transport_fare = float(row.get("transportation_fare") or row.get("final_price") or row.get("estimated_quote") or 0.0)
    garage = float(row.get("garage_travel_charge") or 0.0)
    tolls = float(row.get("tolls_amount") or 0.0)
    parking = float(row.get("parking_amount") or 0.0)
    other_fees = float(row.get("additional_fees") or 0.0)
    total_company_charges = round(transport_fare + garage + tolls + parking + other_fees, 2)

    if gratuity_row:
        gratuity_amt = float(gratuity_row.get("gratuity_amount") or 0.0)
        gratuity_pct = float(gratuity_row.get("gratuity_percentage") or 0.0)
        gratuity_method = gratuity_row.get("payment_method") or "none"
        gratuity_type = gratuity_row.get("gratuity_type") or "none"
        gratuity_ref = gratuity_row.get("payment_reference")
        gratuity_status = gratuity_row.get("payment_status")
    else:
        gratuity_amt = float(row.get("gratuity_amount") or 0.0)
        gratuity_pct = float(row.get("gratuity_percentage") or 0.0)
        gratuity_method = row.get("gratuity_method") or "none"
        gratuity_type = "percentage" if gratuity_pct > 0 else "none"
        gratuity_ref = None
        gratuity_status = "recorded" if gratuity_amt > 0 else "none"

    # A card gratuity only counts once Stripe has confirmed it; a pending one is shown but not totalled.
    counted_amt = gratuity_amt if gratuity_status in ("paid", "recorded") else 0.0
    card_gratuity = counted_amt if gratuity_method == "card" else 0.0
    total_card_charged = round(total_company_charges + card_gratuity, 2)
    total_combined = round(total_company_charges + counted_amt, 2)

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
        "payment_reference": row.get("payment_reference"),
        "billable_hours": float(row.get("billable_hours") or row.get("duration_hours") or 3.0),
        "transportation_fare": round(transport_fare, 2),
        "garage_travel_charge": round(garage, 2),
        "tolls_amount": round(tolls, 2),
        "parking_amount": round(parking, 2),
        "additional_fees": round(other_fees, 2),
        "total_company_charges": total_company_charges,
        "gratuity_percentage": gratuity_pct,
        "gratuity_amount": round(gratuity_amt, 2),
        "gratuity_type": gratuity_type,
        "gratuity_method": gratuity_method,
        "gratuity_payment_status": gratuity_status,
        "gratuity_payment_reference": gratuity_ref,
        "gratuity_submitted_at": str(row.get("gratuity_submitted_at")) if row.get("gratuity_submitted_at") else None,
        "total_card_charged": total_card_charged,
        "total_combined_receipt": total_combined,
        "currency": row.get("currency") or "USD"
    }

@router.get("/gratuities/summary")
async def get_gratuities_summary(current_user: dict = Depends(require_staff)):
    rows = await fetch_all("""
        SELECT g.*, b.reference_code, b.full_name, b.pickup_date::text AS pickup_date, b.transportation_fare
        FROM driver_gratuities g
        JOIN bookings b ON b.id = g.booking_id
        WHERE g.payment_status IN ('paid', 'recorded')
        ORDER BY g.created_at DESC;
    """)
    total_driver_gratuities = round(sum(float(r.get("gratuity_amount") or 0) for r in rows), 2)
    return {
        "total_driver_gratuities": total_driver_gratuities,
        "count": len(rows),
        "records": rows
    }

@router.get("/{id}/receipt")
async def get_booking_receipt(id: str, user: Optional[Dict[str, Any]] = Depends(get_optional_user),
                              customer: Optional[Dict[str, Any]] = Depends(get_optional_customer)):
    staff = is_staff(user)
    row = await load_booking_for(id, user, customer)
    grat_row = await fetch_one("SELECT * FROM driver_gratuities WHERE booking_id = $1 AND payment_status <> 'cancelled' ORDER BY created_at DESC LIMIT 1;", row["id"])
    payload = _build_receipt_payload(row, grat_row)
    if not staff:
        payload.pop("email", None)
        payload.pop("phone", None)
    return payload

@router.post("/{id}/gratuity")
async def submit_post_trip_gratuity(id: str, data: Dict[str, Any], request: Request,
                                    customer: Optional[Dict[str, Any]] = Depends(get_optional_customer)):
    await csrf_protect(request)
    if id.isdigit():
        # Public endpoint: bookings are addressed by reference code only.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking reservation not found.")
    current = await load_booking_for(id, None, customer)

    # Security check 1: Only allow gratuity on Completed trips
    if str(current.get("status") or "").strip().lower() != "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Post-trip gratuity is only available after the trip has been marked as Completed."
        )

    # A card checkout the customer abandoned (Stripe sessions are set to expire after 30 minutes)
    # must not block a new attempt forever.
    await execute(
        "UPDATE driver_gratuities SET payment_status = 'cancelled' "
        "WHERE booking_id = $1 AND payment_status = 'pending' AND payment_method = 'card' "
        "AND created_at < now() - interval '35 minutes';",
        current["id"],
    )

    # Security check 2: Prevent duplicate gratuity payments
    existing_grat = await fetch_one(
        "SELECT id FROM driver_gratuities WHERE booking_id = $1 AND payment_status IN ('paid', 'recorded', 'pending') LIMIT 1;",
        current["id"]
    )
    if existing_grat:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Gratuity has already been recorded for this completed trip."
        )

    # Calculate percentage strictly on eligible transportation fare (excluding tolls/parking/taxes)
    # The fare always comes from the stored booking, never from the request.
    transport_fare = float(current.get("transportation_fare") or current.get("final_price") or current.get("estimated_quote") or 0.0)

    gratuity_method = (data.get("gratuity_method") or "none").lower()
    if gratuity_method in ["cash", "cash_to_driver"]:
        normalized_method = "cash_to_driver"
    elif gratuity_method == "card":
        normalized_method = "card"
    elif gratuity_method == "none":
        normalized_method = "none"
    else:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid gratuity method.")

    payment_method = (data.get("payment_method") or current.get("payment_method") or "card").lower()
    if payment_method not in ["card", "cash"]:
        payment_method = "card"

    gratuity_pct = 0.0
    gratuity_amt = 0.0
    gratuity_type = "none"

    if normalized_method != "none":
        if data.get("custom_amount") is not None:
            gratuity_amt = round(float(data["custom_amount"]), 2)
            gratuity_type = "custom"
            gratuity_pct = round((gratuity_amt / transport_fare) * 100, 2) if transport_fare > 0 else 0.0
        elif data.get("gratuity_percentage") is not None:
            gratuity_pct = float(data["gratuity_percentage"])
            gratuity_type = "percentage"
            gratuity_amt = round(transport_fare * (gratuity_pct / 100.0), 2)

    if gratuity_amt < 0 or gratuity_amt > max(transport_fare * 1.0, 500.0):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Gratuity amount is outside the permitted validation range."
        )

    if gratuity_amt == 0.0:
        normalized_method = "none"
        gratuity_pct = 0.0
        gratuity_type = "none"

    grat_ref = f"GRAT-{current['reference_code']}-{int(time.time())}"
    # A card gratuity is only an intent until a verified Stripe webhook confirms payment.
    grat_status = "pending" if normalized_method == "card" else "recorded"

    checkout = None
    if normalized_method == "card":
        # Created from the stored fare and the validated amount; the customer approves on Stripe.
        checkout = create_gratuity_session(current, gratuity_amt, grat_ref)

    grat_row = await fetch_one(
        """
        INSERT INTO driver_gratuities (
            booking_id, driver_id, gratuity_amount, gratuity_type, gratuity_percentage,
            payment_method, payment_status, payment_reference, stripe_session_id, created_at
        ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, CURRENT_TIMESTAMP)
        RETURNING *;
        """,
        current["id"],
        current.get("assigned_chauffeur_id"),
        gratuity_amt,
        gratuity_type,
        gratuity_pct,
        "cash" if normalized_method == "cash_to_driver" else normalized_method,
        grat_status,
        grat_ref,
        checkout["id"] if checkout else None,
    )

    if normalized_method == "card":
        # Booking gratuity fields stay untouched until the webhook confirms payment.
        await log_activity(
            "Post-Trip Gratuity Started",
            f"{current['reference_code']}: card gratuity ${gratuity_amt:.2f} awaiting Stripe confirmation (ref {grat_ref})",
        )
        payload = _build_receipt_payload(current, grat_row)
        payload.pop("email", None)
        payload.pop("phone", None)
        payload["checkout_url"] = checkout["url"]
        return payload

    # The booking's fare, payment_status and total_charged are NOT changed here:
    # a gratuity submission is not proof of payment.
    updated = await fetch_one(
        """
        UPDATE bookings
        SET gratuity_percentage = $1,
            gratuity_amount = $2,
            gratuity_method = $3,
            payment_method = $4,
            gratuity_submitted_at = CURRENT_TIMESTAMP,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = $5
        RETURNING *;
        """,
        gratuity_pct,
        gratuity_amt,
        normalized_method,
        payment_method,
        current["id"]
    )

    await log_activity(
        "Post-Trip Gratuity Recorded",
        f"{updated['reference_code']}: Fare ${transport_fare:.2f}, Driver Gratuity ${gratuity_amt:.2f} ({normalized_method}, {grat_status}, ref {grat_ref})"
    )

    await notify(
        GRATUITY,
        f"Gratuity of ${gratuity_amt:.2f} on {updated['reference_code']}",
        event_key=f"gratuity:{grat_row['id'] if grat_row else updated['id']}",
        body=f"{normalized_method.replace('_', ' ')} · {grat_status}",
        entity_type="booking",
        entity_id=updated["id"],
        link="/admin/payments",
    )

    payload = _build_receipt_payload(updated, grat_row)
    payload.pop("email", None)
    payload.pop("phone", None)
    return payload
