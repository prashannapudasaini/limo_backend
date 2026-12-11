import json
from fastapi import APIRouter, Depends, HTTPException, Request, status
from typing import Dict, Any, Optional
from backend.dependencies import get_optional_user, is_staff
from backend.utils.customer_auth import get_optional_customer, csrf_protect
from backend.config import settings
import asyncpg
from backend.db import fetch_one, execute
from backend.utils.logger import log_activity
from backend.utils.notifications import notify, PAYMENT_RECEIVED, GRATUITY
from backend.utils.email import send_gratuity_thanks_email

router = APIRouter(prefix="/payments", tags=["payments"])


@router.get("/config")
async def get_payment_config():
    """Return payment provider status without exposing secret keys."""
    configured = bool(settings.STRIPE_SECRET_KEY and settings.STRIPE_PUBLISHABLE_KEY)
    return {
        "provider": "stripe",
        "configured": configured,
        "publishable_key": settings.STRIPE_PUBLISHABLE_KEY if configured else None,
        "supported_methods": ["card", "cash"],
        "message": (
            "Stripe card payments active."
            if configured
            else "Card payment provider is awaiting API key configuration in environment variables."
        ),
    }


def _compute_server_booking_total(booking: Dict[str, Any]) -> float:
    """Authoritative server-side fare calculation (never trusts frontend-submitted total)."""
    transport_fare = float(
        booking.get("transportation_fare")
        or booking.get("final_price")
        or booking.get("estimated_quote")
        or 0.0
    )
    garage = float(booking.get("garage_travel_charge") or 0.0)
    tolls = float(booking.get("tolls_amount") or 0.0)
    parking = float(booking.get("parking_amount") or 0.0)
    other = float(booking.get("additional_fees") or 0.0)
    return round(max(0.0, transport_fare + garage + tolls + parking + other), 2)


@router.post("/create-checkout-session")
async def create_checkout_session(data: Dict[str, Any], request: Request,
                                  user: Optional[Dict[str, Any]] = Depends(get_optional_user),
                                  customer: Optional[Dict[str, Any]] = Depends(get_optional_customer)):
    """
    Create a tokenized payment session for a booking's company transportation charges.
    Raw card numbers and CVV values are never accepted or stored.
    """
    if "card_number" in data or "cvv" in data or "cvc" in data:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Raw card details are not permitted. Use tokenized Stripe Checkout.",
        )

    ref_code = (data.get("reference_code") or "").strip()
    if not ref_code:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Booking reference_code is required.",
        )

    if not is_staff(user):
        await csrf_protect(request)
        if customer and not customer["email_verified"]:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Please verify your email address before paying.")
    from backend.routers.bookings import load_booking_for
    booking = await load_booking_for(ref_code, user, customer)
    if str(booking.get("payment_status") or "").lower() == "paid":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This booking is already paid.")

    amount_usd = _compute_server_booking_total(booking)
    if amount_usd <= 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Final transportation fare has not been finalized for this booking yet.",
        )

    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe secret key is not configured. Please set STRIPE_SECRET_KEY in backend .env to enable live card checkout.",
        )

    # Dynamic import so server starts cleanly even if stripe package is optional
    try:
        import stripe  # type: ignore
    except ImportError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe SDK is not installed. Run `pip install stripe` and configure STRIPE_SECRET_KEY.",
        )

    stripe.api_key = settings.STRIPE_SECRET_KEY
    origin = settings.allowed_origins[0] if settings.allowed_origins else "https://rideeverest.com"

    session = stripe.checkout.Session.create(
        payment_method_types=["card"],
        mode="payment",
        line_items=[
            {
                "price_data": {
                    "currency": "usd",
                    "product_data": {
                        "name": f"Everest Executive Limo LLC — {booking['reference_code']}",
                        "description": f"{booking['pickup_location']} to {booking['dropoff_location']}",
                    },
                    "unit_amount": int(round(amount_usd * 100)),
                },
                "quantity": 1,
            }
        ],
        metadata={
            "reference_code": booking["reference_code"],
            "booking_id": str(booking["id"]),
            "payment_scope": "transportation_fare",
        },
        success_url=f"{origin}/receipt/{booking['reference_code']}?payment=success",
        cancel_url=f"{origin}/booking?payment=cancelled&ref={booking['reference_code']}",
    )

    return {
        "checkout_url": session.url,
        "session_id": session.id,
        "amount_usd": amount_usd,
    }


async def _apply_gratuity_event(event_id: str, event_type: str, obj: Dict[str, Any]) -> None:
    """Apply a verified Stripe event for a post-trip gratuity (separate from the company fare)."""
    session_id = obj.get("id")
    row = await fetch_one(
        "SELECT * FROM driver_gratuities WHERE stripe_session_id = $1 LIMIT 1;", session_id
    )
    if not row:
        return

    if event_type == "checkout.session.expired":
        await execute(
            "UPDATE driver_gratuities SET payment_status = 'cancelled' "
            "WHERE id = $1 AND payment_status = 'pending';",
            row["id"],
        )
        return

    if obj.get("payment_status", "paid") != "paid" or row["payment_status"] == "paid":
        return
    paid = round(float(obj.get("amount_total") or 0) / 100.0, 2)
    expected = round(float(row["gratuity_amount"] or 0), 2)
    if abs(paid - expected) > 0.005:
        await log_activity(
            "Gratuity Amount Mismatch",
            f"Gratuity {row['payment_reference']}: Stripe reported ${paid:.2f}, expected ${expected:.2f}. Not applied.",
        )
        return

    updated = await fetch_one(
        """
        UPDATE driver_gratuities
        SET payment_status = 'paid', paid_at = now(), stripe_payment_intent = $2
        WHERE id = $1 AND payment_status = 'pending'
        RETURNING id;
        """,
        row["id"], obj.get("payment_intent"),
    )
    if not updated:
        return  # already applied or cancelled; a duplicate delivery changes nothing

    booking = await fetch_one(
        """
        UPDATE bookings
        SET gratuity_percentage = $1, gratuity_amount = $2, gratuity_method = 'card',
            gratuity_submitted_at = CURRENT_TIMESTAMP, updated_at = CURRENT_TIMESTAMP
        WHERE id = $3
        RETURNING *;
        """,
        row["gratuity_percentage"], row["gratuity_amount"], row["booking_id"],
    )
    if not booking:
        return
    await log_activity(
        "Gratuity Paid (Webhook)",
        f"Booking {booking['reference_code']}: gratuity ${paid:.2f} via Stripe ({row['payment_reference']})",
    )
    await notify(
        GRATUITY,
        f"Card gratuity of ${paid:.2f} received",
        event_key=f"stripe:{event_id}",
        body=booking["reference_code"],
        entity_type="booking",
        entity_id=booking["id"],
        link="/admin/payments",
    )
    try:
        await send_gratuity_thanks_email(booking, paid)
    except Exception:
        pass  # the payment is already recorded; email problems must not fail the webhook


@router.post("/webhook")
async def stripe_webhook(request: Request):
    """Verify Stripe webhook signature and record verified payment status."""
    if not settings.STRIPE_WEBHOOK_SECRET:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="STRIPE_WEBHOOK_SECRET is not configured.",
        )

    payload = await request.body()
    sig_header = request.headers.get("stripe-signature", "")

    # Verify HMAC signature or Stripe SDK
    try:
        import stripe  # type: ignore
        stripe.Webhook.construct_event(
            payload, sig_header, settings.STRIPE_WEBHOOK_SECRET
        )
        # The SDK only verifies the signature. Read the verified payload as plain JSON:
        # from stripe-python v15 an Event is no longer a dict and has no .get().
        event = json.loads(payload)
    except ImportError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stripe SDK is not installed.",
        )
    except Exception:
        # Don't echo parser/signature details back to the caller.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid webhook signature.",
        )

    event_id = event.get("id")
    event_type = event.get("type") or "unknown"
    obj = (event.get("data") or {}).get("object") or {}
    meta = obj.get("metadata") or {}
    ref_code = meta.get("reference_code")
    amount = round(float(obj.get("amount_total") or obj.get("amount") or 0) / 100.0, 2) or None

    # Idempotency: Stripe retries deliveries. The unique event id means each event is
    # recorded once; a duplicate delivery is acknowledged without being applied again.
    booking = await fetch_one("SELECT id FROM bookings WHERE reference_code = $1 LIMIT 1;", ref_code) if ref_code else None
    try:
        claimed = await fetch_one(
            """
            INSERT INTO payment_events (stripe_event_id, event_type, booking_id, reference_code, amount, currency)
            VALUES ($1, $2, $3, $4, $5, $6)
            ON CONFLICT (stripe_event_id) DO UPDATE SET event_type = EXCLUDED.event_type
            RETURNING id, processed_at;
            """,
            event_id, event_type, booking["id"] if booking else None, ref_code, amount,
            (obj.get("currency") or "usd").upper(),
        )
    except asyncpg.UndefinedTableError:
        claimed = {"id": None, "processed_at": None}  # migration 002 not applied yet: payment_reference guard below
    # Only an event that finished processing counts as a duplicate. If an earlier attempt
    # crashed midway, Stripe's retry processes it again (the payment_reference guard and the
    # unique notification key keep that from applying anything twice).
    if claimed.get("processed_at"):
        return {"received": True, "duplicate": True}

    if meta.get("payment_scope") == "driver_gratuity" and event_type in (
        "checkout.session.completed", "checkout.session.expired"
    ):
        await _apply_gratuity_event(event_id, event_type, obj)
        if claimed.get("id"):
            await execute("UPDATE payment_events SET processed_at = now() WHERE id = $1;", claimed["id"])
        return {"received": True}

    if event_type == "checkout.session.completed" and obj.get("payment_status", "paid") == "paid":
        scope = meta.get("payment_scope")
        payment_intent = obj.get("payment_intent") or obj.get("id")

        if ref_code and scope == "transportation_fare":
            existing = await fetch_one(
                "SELECT id, payment_status, payment_reference FROM bookings WHERE reference_code = $1 LIMIT 1;",
                ref_code,
            )
            if existing and existing.get("payment_reference") != payment_intent:
                amount_paid = amount or 0.0
                await fetch_one(
                    """
                    UPDATE bookings
                    SET payment_status = 'paid',
                        payment_method = 'card',
                        payment_reference = $1,
                        total_charged = $2,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE reference_code = $3
                    RETURNING id;
                    """,
                    payment_intent,
                    amount_paid,
                    ref_code,
                )
                await log_activity(
                    "Payment Verified (Webhook)",
                    f"Booking {ref_code} paid ${amount_paid:.2f} via Stripe ({payment_intent})",
                )
                await notify(
                    PAYMENT_RECEIVED,
                    f"Card payment of ${amount_paid:.2f} received",
                    event_key=f"stripe:{event_id}",
                    body=ref_code,
                    entity_type="booking",
                    entity_id=existing["id"],
                    link="/admin/payments",
                )

    if claimed.get("id"):
        await execute("UPDATE payment_events SET processed_at = now() WHERE id = $1;", claimed["id"])

    return {"received": True}
