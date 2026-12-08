"""
Server-side admin notifications.

Notifications are only ever created here, by the server, after the underlying record
is saved (booking, contact message) or after a Stripe webhook is verified. Never from
the browser. The unique event_key makes every call idempotent, and a failure is logged
but never raised: a notification problem must not lose a customer's booking.
"""
from typing import Optional
from backend.db import execute

NEW_BOOKING = "new_booking"
CONTACT_MESSAGE = "contact_message"
PAYMENT_RECEIVED = "payment_received"
GRATUITY = "gratuity"


async def notify(
    type_: str,
    title: str,
    event_key: str,
    body: Optional[str] = None,
    entity_type: Optional[str] = None,
    entity_id: Optional[int] = None,
    link: Optional[str] = None,
) -> None:
    try:
        await execute(
            """
            INSERT INTO notifications (type, title, body, entity_type, entity_id, link, event_key)
            VALUES ($1, $2, $3, $4, $5, $6, $7)
            ON CONFLICT (event_key) DO NOTHING;
            """,
            type_, title[:255], body, entity_type, entity_id, link, event_key[:200],
        )
    except Exception as exc:  # table missing before migration 001, DB hiccup, etc.
        print(f"[Notifications] Warning: could not record {event_key}: {exc}")
