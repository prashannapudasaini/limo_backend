import smtplib
import asyncio
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, Any
from backend.config import settings
from backend.db import execute

async def record_email_log(booking_id: Any, recipient_email: str, email_type: str, subject: str, status_text: str, error_message: str = None):
    try:
        await execute(
            """
            INSERT INTO sent_emails_log (booking_id, recipient_email, email_type, subject, status, error_message, created_at)
            VALUES ($1, $2, $3, $4, $5, $6, CURRENT_TIMESTAMP);
            """,
            int(booking_id) if booking_id and str(booking_id).isdigit() else None,
            recipient_email,
            email_type,
            subject,
            status_text,
            error_message
        )
    except Exception as e:
        print(f"[EmailLog] Warning: could not write to sent_emails_log: {e}")

def _send_smtp_sync(to_email: str, subject: str, html_content: str):
    if not settings.SMTP_HOST or not settings.SMTP_USER or not settings.SMTP_PASS:
        # Dev mode / no credentials configured
        print(f"[EmailService] [Dev Mode] SMTP not configured. Skipped dispatch to {to_email} ({subject})")
        return False, "SMTP credentials not configured"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f'"Everest Executive Limousine" <{settings.SMTP_USER}>'
    msg["To"] = to_email
    msg.attach(MIMEText(html_content, "html"))

    try:
        if settings.SMTP_PORT == 465:
            with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
                server.login(settings.SMTP_USER, settings.SMTP_PASS)
                server.send_message(msg)
        else:
            with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
                server.starttls()
                server.login(settings.SMTP_USER, settings.SMTP_PASS)
                server.send_message(msg)
        return True, None
    except Exception as err:
        print(f"[EmailService] Error sending email to {to_email}: {err}")
        return False, str(err)

async def send_business_notification_email(booking: Dict[str, Any]):
    recipient = "202322abl@gmail.com"
    ref = booking.get("reference_code", "EEL-BOOKING")
    subject = f"[NEW REQUEST] {ref} — {booking.get('full_name')} ({booking.get('service_type')})"
    
    html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="margin: 0; padding: 24px; background-color: #0B0B0C; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #F7F5F0;">
      <div style="max-width: 600px; margin: 0 auto; background-color: #151517; border: 1px solid #C5A46D; border-radius: 12px; overflow: hidden;">
        <div style="padding: 24px 32px; background: #1D1D20; border-bottom: 1px solid rgba(197, 164, 109, 0.3);">
          <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 2px; color: #C5A46D; font-weight: 700;">Everest Executive Limo LLC &bull; Dispatch Notice</span>
          <h1 style="margin: 8px 0 0 0; font-size: 22px; color: #FFFFFF; font-weight: 600;">New Itinerary & Quote Request</h1>
        </div>
        <div style="padding: 16px 32px; background-color: #1D1D20; border-bottom: 1px solid #2A2A2E;">
          <span style="font-size: 12px; color: #A7A5A0;">Reference: </span>
          <strong style="font-size: 16px; color: #C5A46D;">{ref}</strong>
        </div>
        <div style="padding: 24px 32px;">
          <p><strong>Client:</strong> {booking.get('full_name')} ({booking.get('email')}, {booking.get('phone')})</p>
          <p><strong>Service:</strong> {booking.get('service_type')}</p>
          <p><strong>Pickup:</strong> {booking.get('pickup_location')}</p>
          <p><strong>Destination:</strong> {booking.get('dropoff_location')}</p>
          <p><strong>Schedule:</strong> {booking.get('pickup_date')} at {booking.get('pickup_time')}</p>
          <p><strong>Vehicle:</strong> {booking.get('vehicle_preference')}</p>
          <p><strong>Passengers / Bags:</strong> {booking.get('passengers', 1)} pax / {booking.get('luggage', 1)} bags</p>
        </div>
      </div>
    </body>
    </html>
    """

    success, err = await asyncio.to_thread(_send_smtp_sync, recipient, subject, html)
    await record_email_log(booking.get("id"), recipient, "business_notification", subject, "sent" if success else "queued_dev", err)

async def send_customer_confirmation_email(booking: Dict[str, Any]):
    recipient = booking.get("email")
    if not recipient:
        return

    ref = booking.get("reference_code", "EEL-BOOKING")
    subject = f"Booking Request Received — {ref} | Everest Executive Limousine"

    html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="margin: 0; padding: 24px; background-color: #0B0B0C; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #F7F5F0;">
      <div style="max-width: 600px; margin: 0 auto; background-color: #151517; border: 1px solid #C5A46D; border-radius: 12px; overflow: hidden;">
        <div style="padding: 28px 32px; background: #1D1D20; text-align: center; border-bottom: 1px solid rgba(197, 164, 109, 0.3);">
          <h1 style="margin: 0; font-size: 22px; color: #FFFFFF;">Itinerary Confirmation Pending</h1>
          <p style="margin: 6px 0 0 0; color: #A7A5A0; font-size: 13px;">Reference Code: <strong style="color: #C5A46D;">{ref}</strong></p>
        </div>
        <div style="padding: 24px 32px;">
          <p>Dear {booking.get('full_name')},</p>
          <p>Thank you for choosing Everest Executive Limo LLC. Our team has received your reservation request from <strong>{booking.get('pickup_location')}</strong> to <strong>{booking.get('dropoff_location')}</strong> scheduled for <strong>{booking.get('pickup_date')} at {booking.get('pickup_time')}</strong>.</p>
          <p>A coordinator will review your route and deliver your confirmation and chauffeur details.</p>
          <p style="margin-top: 24px; font-size: 12px; color: #A7A5A0;">For urgent assistance, call or WhatsApp us directly at +1 (929) 403-7867.</p>
        </div>
      </div>
    </body>
    </html>
    """

    success, err = await asyncio.to_thread(_send_smtp_sync, recipient, subject, html)
    await record_email_log(booking.get("id"), recipient, "customer_confirmation", subject, "sent" if success else "queued_dev", err)

async def send_contact_notification_email(contact: Dict[str, Any]):
    recipient = "202322abl@gmail.com"
    subject = f"[NEW CONTACT MESSAGE] {contact.get('subject') or 'General Inquiry'} — {contact.get('name')}"

    html = f"""
    <!DOCTYPE html>
    <html>
    <head><meta charset="utf-8"></head>
    <body style="margin: 0; padding: 24px; background-color: #0B0B0C; font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; color: #F7F5F0;">
      <div style="max-width: 600px; margin: 0 auto; background-color: #151517; border: 1px solid #C5A46D; border-radius: 12px; overflow: hidden;">
        <div style="padding: 24px 32px; background: #1D1D20; border-bottom: 1px solid rgba(197, 164, 109, 0.3);">
          <span style="font-size: 11px; text-transform: uppercase; letter-spacing: 2px; color: #C5A46D; font-weight: 700;">Everest Executive Limo LLC &bull; Contact Inquiry</span>
          <h1 style="margin: 8px 0 0 0; font-size: 20px; color: #FFFFFF; font-weight: 600;">New Client Message</h1>
        </div>
        <div style="padding: 24px 32px;">
          <p><strong>Name:</strong> {contact.get('name')}</p>
          <p><strong>Email:</strong> {contact.get('email')}</p>
          <p><strong>Phone:</strong> {contact.get('phone') or 'Not provided'}</p>
          <p><strong>Subject:</strong> {contact.get('subject') or 'General Inquiry'}</p>
          <div style="margin-top: 16px; padding: 14px; background: #1D1D20; border-radius: 8px; border-left: 3px solid #C5A46D;">
            <p style="margin: 0; white-space: pre-wrap;">{contact.get('message')}</p>
          </div>
        </div>
      </div>
    </body>
    </html>
    """

    success, err = await asyncio.to_thread(_send_smtp_sync, recipient, subject, html)
    await record_email_log(None, recipient, "contact_notification", subject, "sent" if success else "queued_dev", err)
