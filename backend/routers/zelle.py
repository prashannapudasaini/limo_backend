"""
Zelle payments.

Zelle has no merchant API: the customer sends money from their own bank app to the business's
enrolled email or U.S. mobile number, using the booking reference as the memo. This module
shows the instructions, records the customer's "I've sent it" report, and lets staff confirm or
decline once the money is (or is not) in the business bank account. Nothing here moves money.
In demo mode the page says clearly that no real money should be sent.
"""
import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from backend.config import settings
from backend.db import fetch_one
from backend.dependencies import require_staff
from backend.routers.bookings import load_booking_for
from backend.routers.payments import _compute_server_booking_total
from backend.utils.customer_auth import csrf_protect, require_verified_customer
from backend.utils.logger import log_activity
from backend.utils.notifications import PAYMENT_RECEIVED, notify

router = APIRouter(prefix="/payments/zelle", tags=["zelle"])

PENDING = "zelle_pending_verification"
NOT_RECEIVED = "zelle_not_received"


def _recipient() -> str:
    return settings.ZELLE_RECIPIENT.strip() or ("demo-payments@rideeverest.com" if settings.ZELLE_DEMO_MODE else "")


def _ensure_enabled() -> None:
    if not settings.ZELLE_ENABLED or not _recipient():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Zelle payments are not available right now.")


def _amount_due(booking: Dict[str, Any]) -> float:
    amount = _compute_server_booking_total(booking)
    if amount <= 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your fare has not been finalized yet. We will contact you with your price before payment.",
        )
    return amount


def _instructions(booking: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "reference_code": booking["reference_code"],
        "amount": _amount_due(booking),
        "currency": "USD",
        "recipient": _recipient(),
        "recipient_name": settings.ZELLE_RECIPIENT_NAME,
        "memo": booking["reference_code"],
        "demo_mode": settings.ZELLE_DEMO_MODE,
        "payment_status": booking.get("payment_status"),
        "reported_at": booking.get("zelle_reported_at"),
        "steps": [
            "Open your bank's app and choose Zelle.",
            f"Send the exact amount to {settings.ZELLE_RECIPIENT_NAME} at {_recipient()}.",
            f"Type your booking reference {booking['reference_code']} in the memo.",
            "Come back here and tap \"I've sent the payment\". We confirm once it arrives.",
        ],
    }


@router.get("/{ref}")
async def zelle_instructions(ref: str, customer: Dict[str, Any] = Depends(require_verified_customer)):
    _ensure_enabled()
    booking = await load_booking_for(ref, None, customer)
    if str(booking.get("payment_status") or "").lower() == "paid":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This booking is already paid.")
    return _instructions(booking)


class ZelleSentIn(BaseModel):
    confirmation: Optional[str] = Field(default=None, max_length=40)


@router.post("/{ref}/sent")
async def zelle_reported_sent(ref: str, body: ZelleSentIn, request: Request,
                              customer: Dict[str, Any] = Depends(require_verified_customer)):
    """The customer says they sent the money. This is a claim, not proof: staff confirm it."""
    await csrf_protect(request)
    _ensure_enabled()
    booking = await load_booking_for(ref, None, customer)
    if str(booking.get("payment_status") or "").lower() == "paid":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This booking is already paid.")
    amount = _amount_due(booking)
    confirmation = re.sub(r"[^A-Za-z0-9\-]", "", body.confirmation or "")[:40] or None
    updated = await fetch_one(
        """UPDATE bookings SET payment_method = 'zelle', payment_status = $1, zelle_confirmation = $2,
                  zelle_reported_at = now(), updated_at = now()
           WHERE id = $3 AND COALESCE(payment_status, '') <> 'paid'
           RETURNING reference_code, payment_status, zelle_reported_at;""",
        PENDING, confirmation, booking["id"],
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This booking is already paid.")
    await log_activity("Zelle Payment Reported", f"{booking['reference_code']}: customer reports ${amount:.2f} sent by Zelle")
    await notify(
        PAYMENT_RECEIVED,
        f"Zelle payment to check: ${amount:.2f}",
        event_key=f"zelle:{booking['id']}:{updated['zelle_reported_at']}",
        body=f"{booking['reference_code']} · confirm it in your bank app, then mark it received",
        entity_type="booking",
        entity_id=booking["id"],
        link="/admin/payments",
    )
    return {"reference_code": updated["reference_code"], "payment_status": updated["payment_status"]}


class ZelleReviewIn(BaseModel):
    received: bool
    note: Optional[str] = Field(default=None, max_length=200)


@router.post("/{ref}/review")
async def zelle_review(ref: str, body: ZelleReviewIn, user: Dict[str, Any] = Depends(require_staff)):
    """Staff confirm the money arrived in the business account (or that it did not)."""
    booking = await load_booking_for(ref, user, None)
    if str(booking.get("payment_status") or "") != PENDING:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This booking has no Zelle payment waiting for review.")
    new_status = "paid" if body.received else NOT_RECEIVED
    amount = _compute_server_booking_total(booking)
    updated = await fetch_one(
        """UPDATE bookings SET payment_status = $1::varchar,
                  total_charged = CASE WHEN $1::varchar = 'paid' THEN $2::numeric ELSE total_charged END,
                  payment_reference = CASE WHEN $1::varchar = 'paid' THEN COALESCE(zelle_confirmation, 'ZELLE-' || reference_code) ELSE payment_reference END,
                  updated_at = now()
           WHERE id = $3 AND payment_status = $4::varchar
           RETURNING reference_code, payment_status;""",
        new_status, amount, booking["id"], PENDING,
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This payment was already reviewed.")
    await log_activity(
        "Zelle Payment Confirmed" if body.received else "Zelle Payment Not Received",
        f"{booking['reference_code']}: ${amount:.2f}{' · ' + body.note if body.note else ''}",
        user.get("email"), user.get("full_name"),
    )
    return updated
