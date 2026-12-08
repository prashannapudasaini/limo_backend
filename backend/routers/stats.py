from fastapi import APIRouter, Depends
from backend.db import fetch_one, fetch_all

from backend.dependencies import require_admin, require_staff

router = APIRouter(prefix="/stats", tags=["stats"])

@router.get("", dependencies=[Depends(require_staff)])
@router.get("/", dependencies=[Depends(require_staff)])
async def get_dashboard_stats():
    booking_counts = await fetch_one("""
        SELECT 
          COUNT(*)::int AS total_requests,
          COUNT(*) FILTER (WHERE status = 'New Request')::int AS new_requests,
          COUNT(*) FILTER (WHERE status IN ('Under Review', 'Quote Sent', 'Awaiting Customer Response'))::int AS pending_requests,
          COUNT(*) FILTER (WHERE status = 'Confirmed')::int AS confirmed_bookings,
          COUNT(*) FILTER (WHERE status = 'Completed')::int AS completed_bookings
        FROM bookings;
    """)

    fleet_count = await fetch_one("SELECT COUNT(*)::int AS total FROM fleet WHERE is_active = true;")
    services_count = await fetch_one("SELECT COUNT(*)::int AS total FROM services WHERE is_active = true;")
    unread_contacts = await fetch_one("SELECT COUNT(*)::int AS total FROM contacts WHERE is_read = false;")

    recent_bookings = await fetch_all("SELECT * FROM bookings ORDER BY created_at DESC LIMIT 5;")
    recent_messages = await fetch_all("SELECT * FROM contacts ORDER BY created_at DESC LIMIT 5;")
    recent_activity = await fetch_all("SELECT * FROM activity_logs ORDER BY created_at DESC LIMIT 8;")

    return {
        "total_requests": booking_counts.get("total_requests", 0) if booking_counts else 0,
        "new_requests": booking_counts.get("new_requests", 0) if booking_counts else 0,
        "pending_requests": booking_counts.get("pending_requests", 0) if booking_counts else 0,
        "confirmed_bookings": booking_counts.get("confirmed_bookings", 0) if booking_counts else 0,
        "completed_bookings": booking_counts.get("completed_bookings", 0) if booking_counts else 0,
        "total_fleet": fleet_count.get("total", 0) if fleet_count else 0,
        "total_services": services_count.get("total", 0) if services_count else 0,
        "unread_messages": unread_contacts.get("total", 0) if unread_contacts else 0,
        "recent_bookings": recent_bookings,
        "recent_messages": recent_messages,
        "recent_activity": recent_activity,
        "on_time_rate": "99.9%"
    }
