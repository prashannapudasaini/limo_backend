import time
import random
from fastapi import APIRouter, Request
from pydantic import BaseModel
from typing import Optional, List, Any
from backend.db import fetch_one, execute

router = APIRouter(prefix="/chat", tags=["chat"])

class ChatRequest(BaseModel):
    message: str
    sessionId: Optional[str] = None
    history: Optional[List[Any]] = None

PHONE = "(929) 403-7867"


def generate_concierge_reply(user_message: str) -> str:
    msg = (user_message or "").lower()

    if any(k in msg for k in ["tip", "gratuity"]):
        return (
            "Gratuity is always optional. After your trip is completed you can choose 15%, 18%, 20%, 25%, a custom "
            "amount, or no gratuity, and pay by card online or give cash directly to your chauffeur. It is never "
            "charged automatically and is kept separate from the transportation fare."
        )

    if any(k in msg for k in ["airport", "flight", "terminal", "mdt", "phl", "jfk", "lga", "ewr", "iad", "dca", "bwi"]):
        return (
            "Everest Executive Limo LLC provides private SUV transfers to Harrisburg (MDT), Philadelphia (PHL), JFK, "
            "LaGuardia (LGA), Newark (EWR), Baltimore/Washington (BWI) and Washington National (DCA). Share your airline "
            "and flight number when you book and we will plan your pickup around it. You can see your fare on our "
            "booking page before you confirm."
        )

    if any(k in msg for k in ["price", "rate", "cost", "quote", "how much"]):
        return (
            "Our 2025 Lincoln Navigator L is $125 per hour with a 3-hour minimum, billed in 30-minute increments after "
            "that. Travel time to and from our garage is charged. Tolls, parking and applicable fees are not included. "
            "Airport and long-distance fares are quoted up front on our booking page. Gratuity is optional."
        )

    if any(k in msg for k in ["fleet", "car", "vehicle", "suv", "sedan", "sprinter", "navigator", "limo", "stretch", "escalade", "wedding"]):
        return (
            "We offer a black 2025 Lincoln Navigator L, a full-size luxury SUV for up to six passengers, and a Cadillac "
            "Escalade stretch limousine for up to eight guests for weddings and events (custom quote). Both are driven by "
            "a professional chauffeur."
        )

    if any(k in msg for k in ["contact", "phone", "call", "number", "email"]):
        return (
            f"You can reach us at {PHONE} or send a message from our Contact page. We will reply as soon as we can."
        )

    if any(k in msg for k in ["book", "reserve", "schedule", "hire"]):
        return (
            "You can reserve on our booking page: enter pickup, destination, date and time, review the price, then tap "
            "Book My Ride. We take advance reservations and confirm every booking by email."
        )

    return (
        "Welcome to Everest Executive Limo LLC. We provide private luxury SUV transportation across Pennsylvania, with "
        "airport and long-distance service to New York, New Jersey, Maryland and Washington D.C. How can we help with "
        "your trip?"
    )


@router.post("")
@router.post("/")
async def chat_with_concierge(req: ChatRequest, request: Request):
    client_ip = request.client.host if request.client else "127.0.0.1"
    session_id = req.sessionId or f"sess_{int(time.time() * 1000)}_{random.randint(1000, 9999)}"

    try:
        conv = await fetch_one("SELECT id FROM chat_conversations WHERE session_id = $1 LIMIT 1;", session_id)
        if not conv:
            conv = await fetch_one(
                """
                INSERT INTO chat_conversations (session_id, client_ip, created_at, updated_at)
                VALUES ($1, $2, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)
                RETURNING id;
                """,
                session_id, client_ip
            )
            conversation_id = conv["id"]
        else:
            conversation_id = conv["id"]
            await execute("UPDATE chat_conversations SET updated_at = CURRENT_TIMESTAMP WHERE id = $1;", conversation_id)

        # Persist user message
        await execute(
            """
            INSERT INTO chat_messages (conversation_id, sender, content, created_at)
            VALUES ($1, 'user', $2, CURRENT_TIMESTAMP);
            """,
            conversation_id, req.message.strip()
        )

        reply = generate_concierge_reply(req.message)

        # Persist assistant reply
        await execute(
            """
            INSERT INTO chat_messages (conversation_id, sender, content, created_at)
            VALUES ($1, 'assistant', $2, CURRENT_TIMESTAMP);
            """,
            conversation_id, reply
        )

        return {
            "reply": reply,
            "sessionId": session_id
        }
    except Exception as e:
        print(f"[Chat Error] {e}")
        return {
            "reply": f"Welcome to Everest Executive Limo LLC. To reserve a ride, please call {PHONE} or use our booking page.",
            "sessionId": session_id
        }
