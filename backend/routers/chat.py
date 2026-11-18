import time
import random
from fastapi import APIRouter, Request, HTTPException, status
from pydantic import BaseModel
from typing import Optional, List, Any
from backend.db import fetch_one, execute

router = APIRouter(prefix="/chat", tags=["chat"])

class ChatRequest(BaseModel):
    message: str
    sessionId: Optional[str] = None
    history: Optional[List[Any]] = None

def generate_concierge_reply(user_message: str) -> str:
    msg = (user_message or "").lower()

    if any(k in msg for k in ["airport", "flight", "terminal", "mdt", "phl", "jfk", "ewr", "iad", "bwi"]):
        return (
            "Everest Executive Limousine specializes in prompt, seamless airport transfers across "
            "Harrisburg International (MDT), Philadelphia (PHL), Newark Liberty (EWR), JFK, LaGuardia (LGA), "
            "BWI, and Washington Dulles (IAD). We include commercial flight tracking and professional "
            "baggage claim meet & greet. Would you like to reserve an airport transfer online now at our booking page?"
        )

    if any(k in msg for k in ["price", "rate", "cost", "quote", "how much"]):
        return (
            "Our executive chauffeured services start from $195 flat rate for regional airport transfers, "
            "with hourly executive charters from $115/hr (3-hour minimum). Final rates include all amenities "
            "and professional chauffeur service. You can receive an instant quote by choosing your route on "
            "our online booking form or calling Dispatch at +1 (717) 555-0199."
        )

    if any(k in msg for k in ["fleet", "car", "vehicle", "suv", "sedan", "sprinter"]):
        return (
            "Our immaculate executive fleet includes Executive Luxury Sedans (Lincoln Continental / Genesis G90, up to 3 passengers), "
            "Luxury SUVs (Cadillac Escalade ESV / Lincoln Navigator L, up to 6 passengers), and Ultra-Luxury Jet Sprinter Vans (up to 14 passengers). "
            "Every vehicle features acoustic privacy glass, chilled bottled water, Wi-Fi, and executive legroom."
        )

    if any(k in msg for k in ["contact", "phone", "call", "number", "dispatch", "email"]):
        return (
            "Our 24/7 Executive Dispatch line is directly reachable at +1 (717) 555-0199, and our team monitors "
            "reservations@everestlimo.com around the clock for executive and corporate reservations."
        )

    if any(k in msg for k in ["book", "reserve", "schedule", "hire"]):
        return (
            "You can submit your reservation directly through our online booking page (/book-now). Simply select your journey type, "
            "pickup date, time, and vehicle preference, and our dispatch desk will confirm your itinerary immediately with a formal email confirmation."
        )

    return (
        "Welcome to Everest Executive Limousine. We provide premier executive black car and chauffeur service throughout "
        "Pennsylvania, New York, New Jersey, Maryland, and Washington D.C. How may our concierge team assist your travel plans today?"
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
            "reply": "Welcome to Everest Executive Limousine. For immediate chauffeured bookings and 24/7 dispatch assistance, please call +1 (717) 555-0199 or submit an itinerary on our booking page.",
            "sessionId": session_id
        }
