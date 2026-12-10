"""Stripe Checkout for post-trip card gratuities.

The gratuity is its own Checkout session with payment_scope=driver_gratuity, so it is always a
separate charge from the company fare. Nothing is charged until the customer approves on Stripe.
"""
from typing import Any, Dict

from fastapi import HTTPException, status

from backend.config import settings

SESSION_MINUTES = 30  # Stripe's minimum


def create_gratuity_session(booking: Dict[str, Any], amount_usd: float, grat_ref: str) -> Dict[str, Any]:
    if not settings.STRIPE_SECRET_KEY:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Card gratuity is unavailable right now. Please choose cash to the driver or skip the gratuity.",
        )
    try:
        import stripe  # type: ignore
    except ImportError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Card gratuity is unavailable right now. Please choose cash to the driver or skip the gratuity.",
        )
    import time

    stripe.api_key = settings.STRIPE_SECRET_KEY
    origin = settings.allowed_origins[0] if settings.allowed_origins else "https://rideeverest.com"
    ref = booking["reference_code"]
    session = stripe.checkout.Session.create(
        payment_method_types=["card"],
        mode="payment",
        line_items=[{
            "price_data": {
                "currency": "usd",
                "product_data": {
                    "name": f"Driver gratuity — {ref}",
                    "description": "Optional gratuity for your chauffeur. Separate from the company fare.",
                },
                "unit_amount": int(round(amount_usd * 100)),
            },
            "quantity": 1,
        }],
        metadata={
            "reference_code": ref,
            "booking_id": str(booking["id"]),
            "payment_scope": "driver_gratuity",
            "gratuity_ref": grat_ref,
        },
        expires_at=int(time.time()) + SESSION_MINUTES * 60 + 30,
        success_url=f"{origin}/trip-complete/{ref}?gratuity=success",
        cancel_url=f"{origin}/trip-complete/{ref}?gratuity=cancelled",
    )
    return {"id": session.id, "url": session.url}
