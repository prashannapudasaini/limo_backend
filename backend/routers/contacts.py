import asyncio
import re
from fastapi import APIRouter, HTTPException, Request, status, Depends
from typing import Dict, Any, Optional
from backend.db import fetch_all, fetch_one
from backend.utils.logger import log_activity
from backend.utils.email import send_contact_notification_email
from backend.utils.notifications import notify, CONTACT_MESSAGE
from backend.utils.rate_limiter import rate_limiter, get_client_ip

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

from backend.dependencies import require_admin, require_staff

router = APIRouter(tags=["contacts"])

@router.get("/contact", dependencies=[Depends(require_staff)])
@router.get("/messages", dependencies=[Depends(require_staff)])
async def get_contacts(search: Optional[str] = None, date: Optional[str] = None):
    sql = """
        SELECT id, name, email, phone, subject, message, is_read, internal_notes, responded_by, created_at, updated_at
        FROM contacts
        WHERE 1=1
    """
    params = []
    if date:
        params.append(date)
        sql += f" AND created_at::date = ${len(params)}::date"
    if search:
        params.append(f"%{search.strip()}%")
        sql += f""" AND (
            name ILIKE ${len(params)} OR 
            email ILIKE ${len(params)} OR 
            subject ILIKE ${len(params)} OR 
            message ILIKE ${len(params)}
        )"""

    sql += " ORDER BY created_at DESC;"
    return await fetch_all(sql, *params)

@router.post("/contact", status_code=status.HTTP_201_CREATED)
async def submit_contact(c: Dict[str, Any], request: Request):
    client_ip = get_client_ip(request)
    await rate_limiter.check(f"contact:{client_ip}", max_requests=5, window_seconds=60)

    name = (c.get("name") or "").strip()
    email = (c.get("email") or "").strip().lower()
    message = (c.get("message") or "").strip()

    if not name or not email or not message:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Full name, email address, and message are required."
        )
    if not EMAIL_REGEX.match(email):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide a valid email address."
        )

    insert_sql = """
        INSERT INTO contacts (
            name, email, phone, subject, message, is_read, internal_notes,
            created_at, updated_at
        ) VALUES (
            $1, $2, $3, $4, $5, false, '',
            CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
        )
        RETURNING *;
    """

    res = await fetch_one(
        insert_sql,
        name,
        email,
        (c.get("phone") or "").strip(),
        (c.get("subject") or "General Inquiry").strip(),
        message
    )

    await log_activity("Contact Enquiry Received", f"From: {res['name']} ({res['email']})")
    asyncio.create_task(send_contact_notification_email(res))
    await notify(
        CONTACT_MESSAGE,
        f"Message from {res['name']}",
        event_key=f"contact:{res['id']}:created",
        body=(res.get("subject") or "")[:200],
        entity_type="contact",
        entity_id=res["id"],
        link="/admin/messages",
    )
    return {
        "success": True,
        "message": "Thank you for reaching out. Our team has received your message."
    }

@router.patch("/contact/{id}/read", dependencies=[Depends(require_staff)])
@router.patch("/messages/{id}/read", dependencies=[Depends(require_staff)])
async def toggle_contact_read(id: int):
    updated = await fetch_one(
        """
        UPDATE contacts 
        SET is_read = NOT is_read, updated_at = CURRENT_TIMESTAMP 
        WHERE id = $1 
        RETURNING *;
        """,
        id
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found.")
    return updated

async def update_contact_handler(id: int, body: Dict[str, Any]):
    current = await fetch_one("SELECT * FROM contacts WHERE id = $1 LIMIT 1;", id)
    if not current:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found.")

    updates = []
    params = []
    if "internal_notes" in body and body["internal_notes"] is not None:
        params.append(body["internal_notes"])
        updates.append(f"internal_notes = ${len(params)}")

    if "is_read" in body and body["is_read"] is not None:
        params.append(bool(body["is_read"]))
        updates.append(f"is_read = ${len(params)}")

    if not updates:
        return current

    updates.append("updated_at = CURRENT_TIMESTAMP")
    params.append(id)

    update_sql = f"UPDATE contacts SET {', '.join(updates)} WHERE id = ${len(params)} RETURNING *;"
    return await fetch_one(update_sql, *params)

@router.patch("/contact/{id}", dependencies=[Depends(require_staff)])
@router.patch("/messages/{id}", dependencies=[Depends(require_staff)])
async def patch_contact(id: int, body: Dict[str, Any]):
    return await update_contact_handler(id, body)

@router.put("/contact/{id}", dependencies=[Depends(require_staff)])
@router.put("/messages/{id}", dependencies=[Depends(require_staff)])
async def put_contact(id: int, body: Dict[str, Any]):
    return await update_contact_handler(id, body)

@router.delete("/contact/{id}", dependencies=[Depends(require_admin)])
@router.delete("/messages/{id}", dependencies=[Depends(require_admin)])
async def delete_contact(id: int):
    removed = await fetch_one("DELETE FROM contacts WHERE id = $1 RETURNING *;", id)
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Message not found.")
    await log_activity("Message Deleted", f"Removed message from: {removed['name']}")
    return {"success": True, "removed": removed}
