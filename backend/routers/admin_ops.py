"""
Read APIs for the admin business modules, plus team management.

Definitions used throughout (shown to admins in the UI):
- Fare: final_price, else transportation_fare, else estimated_quote. Gratuities are excluded
  (they belong to the chauffeur).
- Revenue: fare of Completed trips, dated by pickup date, in the business's local time.
- Customers: a view over bookings grouped by lower-cased email. There is no customers table.
"""
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from backend.config import settings
from backend.db import execute, fetch_all, fetch_one
from backend.dependencies import require_admin, require_roles, require_staff
from backend.utils.logger import log_activity
from backend.utils.rate_limiter import get_client_ip
from backend.utils.security import hash_password

router = APIRouter(prefix="/admin", tags=["admin"])
require_owner = require_roles("superadmin")

FARE = "COALESCE(b.final_price, b.transportation_fare, b.estimated_quote, 0)"
TODAY = "(now() AT TIME ZONE $1)::date"
ACTIVE_TRIP = "('Confirmed', 'Chauffeur Dispatched')"
CONVERTED = "('Confirmed', 'Chauffeur Dispatched', 'Completed')"


def _d(value: Optional[str], name: str) -> Optional[date]:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"{name} must be YYYY-MM-DD")


# ---------------------------------------------------------------- overview
@router.get("/overview", dependencies=[Depends(require_staff)])
async def overview():
    tz = settings.BUSINESS_TZ
    counts = await fetch_one(
        f"""
        SELECT
          COUNT(*) FILTER (WHERE status = 'New Request')::int AS new_requests,
          COUNT(*) FILTER (WHERE status IN ('Under Review', 'Quote Sent', 'Awaiting Customer Response'))::int AS awaiting_action,
          COUNT(*) FILTER (WHERE status IN {ACTIVE_TRIP}
                           AND pickup_date BETWEEN {TODAY} AND {TODAY} + 6)::int AS upcoming_7d
        FROM bookings;
        """,
        tz,
    )
    revenue = await fetch_one(
        f"""
        SELECT
          COALESCE(SUM({FARE}) FILTER (WHERE date_trunc('month', b.pickup_date) = date_trunc('month', {TODAY})), 0) AS month,
          COALESCE(SUM({FARE}) FILTER (WHERE date_trunc('month', b.pickup_date) = date_trunc('month', {TODAY}) - interval '1 month'), 0) AS prev_month
        FROM bookings b WHERE b.status = 'Completed';
        """,
        tz,
    )
    next_pickup = await fetch_one(
        f"""
        SELECT * FROM bookings
        WHERE status IN {ACTIVE_TRIP}
          AND (pickup_date + pickup_time) >= (now() AT TIME ZONE $1)
        ORDER BY pickup_date, pickup_time
        LIMIT 1;
        """,
        tz,
    )
    weekly = await fetch_all(
        f"""
        WITH weeks AS (
          SELECT generate_series(date_trunc('week', {TODAY}) - interval '11 weeks',
                                 date_trunc('week', {TODAY}), interval '1 week')::date AS week_start
        )
        SELECT w.week_start,
               COALESCE(SUM({FARE}), 0) AS total,
               COUNT(b.id)::int AS trips
        FROM weeks w
        LEFT JOIN bookings b ON b.status = 'Completed'
             AND date_trunc('week', b.pickup_date)::date = w.week_start
        GROUP BY w.week_start ORDER BY w.week_start;
        """,
        tz,
    )
    needs_action = await fetch_all(
        f"""
        SELECT * FROM bookings
        WHERE status IN ('New Request', 'Under Review')
        -- upcoming trips first (soonest first), then requests whose date has already passed
        ORDER BY (pickup_date < {TODAY}), pickup_date ASC, pickup_time ASC
        LIMIT 8;
        """,
        tz,
    )
    messages = await fetch_all(
        "SELECT id, name, subject, created_at, is_read FROM contacts ORDER BY created_at DESC LIMIT 5;"
    )
    return {
        "counts": counts or {},
        "revenue": {**(revenue or {"month": 0, "prev_month": 0}), "currency": "USD"},
        "next_pickup": next_pickup,
        "weekly_revenue": weekly,
        "needs_action": needs_action,
        "recent_messages": messages,
    }


# ---------------------------------------------------------------- calendar
# One vehicle: a trip blocks it from pickup until the return (round trips), for the booked
# hours (hourly), or for 3 hours (one way, including the drive back to base).
DEFAULT_BLOCK = timedelta(hours=3)


def _trip_window(b: Dict[str, Any]):
    try:
        start = datetime.fromisoformat(f"{b['pickup_date']}T{str(b['pickup_time'])[:8]}")
    except (TypeError, ValueError):
        return None
    if b.get("return_date") and b.get("return_time"):
        try:
            end = datetime.fromisoformat(f"{b['return_date']}T{str(b['return_time'])[:8]}") + timedelta(hours=1)
            if end > start:
                return start, end
        except ValueError:
            pass
    hours = b.get("billable_hours") or b.get("duration_hours")
    if hours:
        return start, start + timedelta(hours=float(hours))
    return start, start + DEFAULT_BLOCK


def find_conflicts(bookings: List[Dict[str, Any]]) -> List[List[int]]:
    active = [b for b in bookings if b.get("status") in ("Confirmed", "Chauffeur Dispatched")]
    windows = [(b["id"], w) for b in active if (w := _trip_window(b))]
    windows.sort(key=lambda x: x[1][0])
    out = []
    for i, (id_a, (s_a, e_a)) in enumerate(windows):
        for id_b, (s_b, e_b) in windows[i + 1:]:
            if s_b >= e_a:
                break
            out.append([id_a, id_b])
    return out


@router.get("/calendar", dependencies=[Depends(require_staff)])
async def calendar(from_: str = Query(..., alias="from"), to: str = Query(...)):
    start, end = _d(from_, "from"), _d(to, "to")
    if end < start or (end - start).days > 62:
        raise HTTPException(status_code=422, detail="Range must be 0 to 62 days.")
    rows = await fetch_all(
        """
        SELECT id, reference_code, status, service_type, trip_type, pickup_date, pickup_time,
               return_date, return_time, duration_hours, billable_hours, full_name,
               pickup_location, dropoff_location, passengers, flight_number
        FROM bookings
        WHERE pickup_date BETWEEN $1 AND $2 AND status <> 'Cancelled'
        ORDER BY pickup_date, pickup_time;
        """,
        start, end,
    )
    return {"bookings": rows, "conflicts": find_conflicts(rows)}


# ---------------------------------------------------------------- customers
_CUSTOMER_SELECT = f"""
    SELECT LOWER(b.email) AS email,
           (ARRAY_AGG(b.full_name ORDER BY b.created_at DESC))[1] AS name,
           (ARRAY_AGG(b.phone ORDER BY b.created_at DESC))[1] AS phone,
           COUNT(*)::int AS trips,
           COUNT(*) FILTER (WHERE b.status = 'Completed')::int AS completed,
           COUNT(*) FILTER (WHERE b.status = 'Cancelled')::int AS cancelled,
           COALESCE(SUM({FARE}) FILTER (WHERE b.status = 'Completed'), 0) AS total_spend,
           MIN(b.created_at) AS first_request,
           MAX(b.pickup_date) FILTER (WHERE b.pickup_date <= {TODAY}) AS last_trip,
           MIN(b.pickup_date) FILTER (WHERE b.pickup_date >= {TODAY} AND b.status NOT IN ('Cancelled', 'Completed')) AS next_trip
    FROM bookings b
"""

_SORTS = {"recent": "MAX(b.created_at) DESC", "trips": "trips DESC, MAX(b.created_at) DESC", "spend": "total_spend DESC, trips DESC"}


@router.get("/customers", dependencies=[Depends(require_staff)])
async def customers(q: Optional[str] = Query(None, max_length=100), sort: str = "recent", limit: int = Query(300, ge=1, le=1000)):
    order = _SORTS.get(sort, _SORTS["recent"])
    args: List[Any] = [settings.BUSINESS_TZ]
    where = ""
    if q and q.strip():
        args.append(f"%{q.strip()}%")
        where = "WHERE b.email ILIKE $2 OR b.full_name ILIKE $2 OR b.phone ILIKE $2"
    args.append(limit)
    rows = await fetch_all(
        f"{_CUSTOMER_SELECT} {where} GROUP BY LOWER(b.email) ORDER BY {order} LIMIT ${len(args)};",
        *args,
    )
    return {"customers": rows}


@router.get("/customers/detail", dependencies=[Depends(require_staff)])
async def customer_detail(email: str = Query(..., min_length=3, max_length=255)):
    key = email.strip().lower()
    customer = await fetch_one(f"{_CUSTOMER_SELECT} WHERE LOWER(b.email) = $2 GROUP BY LOWER(b.email);", settings.BUSINESS_TZ, key)
    if not customer:
        raise HTTPException(status_code=404, detail="Customer not found.")
    bookings = await fetch_all(
        f"""
        SELECT b.id, b.reference_code, b.status, b.service_type, b.pickup_date, b.pickup_time,
               b.pickup_location, b.dropoff_location, {FARE} AS amount, b.payment_status
        FROM bookings b WHERE LOWER(b.email) = $1
        ORDER BY b.pickup_date DESC, b.pickup_time DESC LIMIT 200;
        """,
        key,
    )
    return {"customer": customer, "bookings": bookings}


# ---------------------------------------------------------------- payments
_PAYMENT_STATUSES = {"pending", "paid", "refunded", "failed"}


@router.get("/payments", dependencies=[Depends(require_admin)])
async def payments(status_: Optional[str] = Query(None, alias="status"), limit: int = Query(300, ge=1, le=1000)):
    tz = settings.BUSINESS_TZ
    if status_ and status_ not in _PAYMENT_STATUSES:
        raise HTTPException(status_code=422, detail="Unknown payment status.")
    summary = await fetch_one(
        f"""
        SELECT
          COALESCE(SUM({FARE}) FILTER (WHERE b.payment_status = 'paid'
              AND date_trunc('month', b.pickup_date) = date_trunc('month', {TODAY})), 0) AS collected_month,
          COALESCE(SUM({FARE}) FILTER (WHERE b.status IN {CONVERTED}
              AND COALESCE(b.payment_status, 'pending') NOT IN ('paid', 'refunded')), 0) AS outstanding,
          COUNT(*) FILTER (WHERE b.status IN {CONVERTED}
              AND COALESCE(b.payment_status, 'pending') NOT IN ('paid', 'refunded'))::int AS outstanding_count,
          COALESCE(SUM(b.gratuity_amount) FILTER (WHERE date_trunc('month', b.pickup_date) = date_trunc('month', {TODAY})), 0) AS gratuity_month,
          COALESCE(SUM(b.gratuity_amount) FILTER (WHERE b.gratuity_method = 'card'
              AND date_trunc('month', b.pickup_date) = date_trunc('month', {TODAY})), 0) AS gratuity_card_month,
          COALESCE(SUM(b.gratuity_amount) FILTER (WHERE b.gratuity_method IN ('cash', 'cash_to_driver')
              AND date_trunc('month', b.pickup_date) = date_trunc('month', {TODAY})), 0) AS gratuity_cash_month,
          COALESCE(ROUND(AVG({FARE}) FILTER (WHERE b.status = 'Completed'
              AND b.pickup_date >= {TODAY} - 90), 2), 0) AS avg_fare
        FROM bookings b;
        """,
        tz,
    )
    rows = await fetch_all(
        f"""
        SELECT b.id, b.reference_code, b.full_name, b.status, b.pickup_date, b.payment_method,
               COALESCE(b.payment_status, 'pending') AS payment_status, b.payment_reference,
               {FARE} AS fare, COALESCE(b.gratuity_amount, 0) AS gratuity_amount,
               {FARE} + COALESCE(b.gratuity_amount, 0) AS total
        FROM bookings b
        WHERE (b.status IN {CONVERTED} OR b.payment_status IS NOT NULL AND b.payment_status <> 'pending')
          AND ($1::text IS NULL OR COALESCE(b.payment_status, 'pending') = $1)
        ORDER BY b.pickup_date DESC
        LIMIT $2;
        """,
        status_, limit,
    )
    try:
        events = await fetch_all(
            "SELECT id, event_type, reference_code, amount, currency, received_at FROM payment_events ORDER BY received_at DESC LIMIT 20;"
        )
    except asyncpg.UndefinedTableError:
        events = []
    return {"summary": {**(summary or {}), "currency": "USD"}, "rows": rows, "events": events}


# ---------------------------------------------------------------- reports
@router.get("/reports/summary", dependencies=[Depends(require_admin)])
async def report_summary(from_: str = Query(..., alias="from"), to: str = Query(...)):
    start, end = _d(from_, "from"), _d(to, "to")
    if end < start or (end - start).days > 731:
        raise HTTPException(status_code=422, detail="Range must be 0 to 2 years.")
    totals = await fetch_one(
        f"""
        WITH req AS (SELECT * FROM bookings b WHERE (b.created_at AT TIME ZONE $3)::date BETWEEN $1 AND $2),
             done AS (SELECT * FROM bookings b WHERE b.status = 'Completed' AND b.pickup_date BETWEEN $1 AND $2)
        SELECT
          (SELECT COUNT(*) FROM req)::int AS requests,
          (SELECT COUNT(*) FROM req WHERE status = 'Cancelled')::int AS cancelled,
          (SELECT COUNT(*) FROM req WHERE status IN {CONVERTED})::int AS converted,
          (SELECT COUNT(*) FROM done)::int AS completed,
          (SELECT COALESCE(SUM({FARE}), 0) FROM done b) AS revenue,
          (SELECT COALESCE(ROUND(AVG({FARE}), 2), 0) FROM done b) AS avg_fare,
          (SELECT COALESCE(SUM(gratuity_amount), 0) FROM done) AS gratuity;
        """,
        start, end, settings.BUSINESS_TZ,
    ) or {}
    totals["conversion_rate"] = round(totals.get("converted", 0) / totals["requests"], 4) if totals.get("requests") else 0
    by_month = await fetch_all(
        f"""
        WITH months AS (
          SELECT generate_series(date_trunc('month', $1::date), date_trunc('month', $2::date), interval '1 month')::date AS m
        )
        SELECT to_char(months.m, 'YYYY-MM') AS month,
               COALESCE(SUM({FARE}), 0) AS revenue, COUNT(b.id)::int AS trips
        FROM months
        LEFT JOIN bookings b ON b.status = 'Completed' AND b.pickup_date BETWEEN $1 AND $2
             AND date_trunc('month', b.pickup_date)::date = months.m
        GROUP BY months.m ORDER BY months.m;
        """,
        start, end,
    )
    req_filter = "(b.created_at AT TIME ZONE $3)::date BETWEEN $1 AND $2"
    by_service = await fetch_all(
        f"""SELECT COALESCE(NULLIF(b.service_type, ''), 'Not specified') AS label, COUNT(*)::int AS trips
            FROM bookings b WHERE {req_filter} GROUP BY 1 ORDER BY trips DESC LIMIT 8;""",
        start, end, settings.BUSINESS_TZ,
    )
    top_pickups = await fetch_all(
        f"""SELECT b.pickup_location AS label, COUNT(*)::int AS trips
            FROM bookings b WHERE {req_filter} GROUP BY 1 ORDER BY trips DESC LIMIT 5;""",
        start, end, settings.BUSINESS_TZ,
    )
    breakdown = await fetch_all(
        f"""SELECT b.status::text AS status, COUNT(*)::int AS count
            FROM bookings b WHERE {req_filter} GROUP BY 1 ORDER BY count DESC;""",
        start, end, settings.BUSINESS_TZ,
    )
    return {
        "period": {"from": str(start), "to": str(end)},
        "totals": totals,
        "revenue_by_month": by_month,
        "by_service": by_service,
        "top_pickups": top_pickups,
        "status_breakdown": breakdown,
    }


# ---------------------------------------------------------------- team
ASSIGNABLE_ROLES = ("manager", "dispatcher", "chauffeur")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class NewMember(BaseModel):
    full_name: str = Field(min_length=2, max_length=150)
    email: str = Field(min_length=5, max_length=255)
    role: str
    password: str = Field(min_length=12, max_length=200)


class MemberUpdate(BaseModel):
    role: Optional[str] = None
    status: Optional[str] = None


@router.get("/team")
async def team(_: Dict[str, Any] = Depends(require_owner)):
    members = await fetch_all(
        "SELECT id, full_name, email, role, status, last_login, created_at FROM users ORDER BY role, full_name;"
    )
    return {"members": members}


@router.post("/team", status_code=status.HTTP_201_CREATED)
async def add_member(data: NewMember, request: Request, owner: Dict[str, Any] = Depends(require_owner)):
    email = data.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=422, detail="Enter a valid email address.")
    if data.role not in ASSIGNABLE_ROLES:
        raise HTTPException(status_code=422, detail="Role must be Admin, Dispatcher or Chauffeur.")
    try:
        row = await fetch_one(
            """
            INSERT INTO users (email, password_hash, full_name, role, status)
            VALUES ($1, $2, $3, $4::user_role_enum, 'active')
            RETURNING id, full_name, email, role, status;
            """,
            email, hash_password(data.password), data.full_name.strip(), data.role,
        )
    except asyncpg.UniqueViolationError:
        raise HTTPException(status_code=409, detail="Someone with this email already has an account.")
    await log_activity("Team Member Added", f"{email} as {data.role}", owner["email"], owner["full_name"], get_client_ip(request))
    return row


@router.patch("/team/{member_id}")
async def update_member(member_id: int, data: MemberUpdate, request: Request, owner: Dict[str, Any] = Depends(require_owner)):
    if member_id == owner["id"]:
        raise HTTPException(status_code=400, detail="You can't change your own role or status.")
    target = await fetch_one("SELECT id, email, role FROM users WHERE id = $1;", member_id)
    if not target:
        raise HTTPException(status_code=404, detail="Team member not found.")
    if target["role"] == "superadmin":
        raise HTTPException(status_code=400, detail="The owner account can't be changed here.")
    if data.role is not None and data.role not in ASSIGNABLE_ROLES:
        raise HTTPException(status_code=422, detail="Role must be Admin, Dispatcher or Chauffeur.")
    if data.status is not None and data.status not in ("active", "suspended"):
        raise HTTPException(status_code=422, detail="Status must be active or suspended.")
    if data.role is None and data.status is None:
        raise HTTPException(status_code=422, detail="Nothing to update.")
    await execute(
        """
        UPDATE users SET role = COALESCE($2::user_role_enum, role),
                         status = COALESCE($3::user_status_enum, status)
        WHERE id = $1;
        """,
        member_id, data.role, data.status,
    )
    await log_activity(
        "Team Member Updated",
        f"{target['email']}: role={data.role or 'unchanged'}, status={data.status or 'unchanged'}",
        owner["email"], owner["full_name"], get_client_ip(request),
    )
    return {"success": True}
