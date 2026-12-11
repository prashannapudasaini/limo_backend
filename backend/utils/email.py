import html as html_lib
import smtplib
import asyncio
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Dict, Any
from backend.config import settings
from backend.db import execute

def _esc(value: Any) -> str:
    """HTML-escape customer-supplied values before placing them in email markup."""
    if value is None:
        return ""
    return html_lib.escape(str(value), quote=True)


def _clean_header(value: str) -> str:
    """Strip CR/LF so customer input cannot inject extra email headers."""
    return " ".join(str(value or "").splitlines()).strip()


async def record_email_log(booking_id: Any, recipient_email: str, email_type: str, subject: str, status_text: str, error_message: str = None):
    try:
        await execute(
            """
            INSERT INTO sent_emails_log (booking_id, recipient_email, email_type, subject, status, error_message)
            VALUES ($1, $2, $3, $4, $5, $6);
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
        print(f"[EmailService] [Dev Mode] SMTP not configured. Skipped dispatch to {to_email} ({subject})")
        return False, "SMTP credentials not configured"

    msg = MIMEMultipart("alternative")
    msg["Subject"] = _clean_header(subject)
    msg["From"] = f'"Everest Executive Limousine" <{settings.SMTP_USER}>'
    msg["To"] = _clean_header(to_email)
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
    recipient = settings.BUSINESS_NOTIFY_EMAIL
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
          <h1 style="margin: 8px 0 0 0; font-size: 22px; color: #FFFFFF; font-weight: 600;">New Itinerary &amp; Quote Request</h1>
        </div>
        <div style="padding: 16px 32px; background-color: #1D1D20; border-bottom: 1px solid #2A2A2E;">
          <span style="font-size: 12px; color: #A7A5A0;">Reference: </span>
          <strong style="font-size: 16px; color: #C5A46D;">{_esc(ref)}</strong>
        </div>
        <div style="padding: 24px 32px;">
          <p><strong>Client:</strong> {_esc(booking.get('full_name'))} ({_esc(booking.get('email'))}, {_esc(booking.get('phone'))})</p>
          <p><strong>Service:</strong> {_esc(booking.get('service_type'))}</p>
          <p><strong>Pickup:</strong> {_esc(booking.get('pickup_location'))}</p>
          <p><strong>Destination:</strong> {_esc(booking.get('dropoff_location'))}</p>
          <p><strong>Schedule:</strong> {_esc(booking.get('pickup_date'))} at {_esc(booking.get('pickup_time'))}</p>
          <p><strong>Vehicle:</strong> {_esc(booking.get('vehicle_preference'))}</p>
          <p><strong>Passengers / Bags:</strong> {_esc(booking.get('passengers', 1))} pax / {_esc(booking.get('luggage', 1))} bags</p>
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
          <p style="margin: 6px 0 0 0; color: #A7A5A0; font-size: 13px;">Reference Code: <strong style="color: #C5A46D;">{_esc(ref)}</strong></p>
        </div>
        <div style="padding: 24px 32px;">
          <p>Dear {_esc(booking.get('full_name'))},</p>
          <p>Thank you for choosing Everest Executive Limo LLC. Our team has received your reservation request from <strong>{_esc(booking.get('pickup_location'))}</strong> to <strong>{_esc(booking.get('dropoff_location'))}</strong> scheduled for <strong>{_esc(booking.get('pickup_date'))} at {_esc(booking.get('pickup_time'))}</strong>.</p>
          <p>A coordinator will review your route and deliver your confirmation and chauffeur details.</p>
          <p style="margin-top: 24px; font-size: 12px; color: #A7A5A0;">For urgent assistance, call or WhatsApp us directly at +1 (929) 403-7867.</p>
        </div>
      </div>
    </body>
    </html>
    """

    success, err = await asyncio.to_thread(_send_smtp_sync, recipient, subject, html)
    await record_email_log(booking.get("id"), recipient, "customer_confirmation", subject, "sent" if success else "queued_dev", err)

async def send_gratuity_thanks_email(booking: Dict[str, Any], amount: float, method_label: str = "card"):
    """Thank-you note after a confirmed gratuity. Fare and gratuity are listed separately."""
    recipient = booking.get("email")
    if not recipient:
        return
    ref = booking.get("reference_code", "")
    subject = f"Thank you for your gratuity — {ref} | Everest Executive Limo LLC"
    fare = float(booking.get("transportation_fare") or booking.get("final_price") or booking.get("estimated_quote") or 0.0)
    site = (settings.allowed_origins[0] if settings.allowed_origins else "https://rideeverest.com")
    link = f"{site}/trip-complete/{ref}"
    html = f"""
    <!DOCTYPE html>
    <html><head><meta charset="utf-8"></head>
    <body style="margin:0;padding:24px;background:#0B0B0C;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#F7F5F0;">
      <div style="max-width:600px;margin:0 auto;background:#151517;border:1px solid #C5A46D;border-radius:12px;overflow:hidden;">
        <div style="padding:28px 32px;background:#1D1D20;text-align:center;border-bottom:1px solid rgba(197,164,109,0.3);">
          <h1 style="margin:0;font-size:22px;color:#FFFFFF;">Thank you</h1>
          <p style="margin:6px 0 0 0;color:#A7A5A0;font-size:13px;">Reference: <strong style="color:#C5A46D;">{_esc(ref)}</strong></p>
        </div>
        <div style="padding:24px 32px;">
          <p>Dear {_esc(booking.get('full_name'))},</p>
          <p>Your {_esc(method_label)} gratuity was received and goes to your chauffeur. Thank you.</p>
          <table style="width:100%;border-collapse:collapse;margin:16px 0;font-size:14px;">
            <tr><td style="padding:6px 0;color:#A7A5A0;">Company fare</td><td style="padding:6px 0;text-align:right;">${fare:,.2f}</td></tr>
            <tr><td style="padding:6px 0;color:#A7A5A0;">Driver gratuity (separate charge)</td><td style="padding:6px 0;text-align:right;">${amount:,.2f}</td></tr>
          </table>
          <p><a href="{_esc(link)}" style="color:#C5A46D;">View your receipt</a></p>
        </div>
      </div>
    </body></html>
    """
    success, err = await asyncio.to_thread(_send_smtp_sync, recipient, subject, html)
    await record_email_log(booking.get("id"), recipient, "gratuity_thanks", subject, "sent" if success else "queued_dev", err)


async def send_contact_notification_email(contact: Dict[str, Any]):
    recipient = settings.BUSINESS_NOTIFY_EMAIL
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
          <p><strong>Name:</strong> {_esc(contact.get('name'))}</p>
          <p><strong>Email:</strong> {_esc(contact.get('email'))}</p>
          <p><strong>Phone:</strong> {_esc(contact.get('phone') or 'Not provided')}</p>
          <p><strong>Subject:</strong> {_esc(contact.get('subject') or 'General Inquiry')}</p>
          <div style="margin-top: 16px; padding: 14px; background: #1D1D20; border-radius: 8px; border-left: 3px solid #C5A46D;">
            <p style="margin: 0; white-space: pre-wrap;">{_esc(contact.get('message'))}</p>
          </div>
        </div>
      </div>
    </body>
    </html>
    """

    success, err = await asyncio.to_thread(_send_smtp_sync, recipient, subject, html)
    await record_email_log(None, recipient, "contact_notification", subject, "sent" if success else "queued_dev", err)


async def send_password_reset_email(to_email: str, full_name: str, reset_link: str):
    """Single-use reset link. The token itself is never logged or stored in plain text."""
    subject = "Reset your Everest Executive admin password"
    html = f"""
    <!DOCTYPE html>
    <html><head><meta charset="utf-8"></head>
    <body style="margin:0;padding:24px;background:#F5F4F1;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#1C1B19;">
      <div style="max-width:520px;margin:0 auto;background:#FFFFFF;border:1px solid #E3E1DB;border-radius:12px;padding:28px;">
        <h1 style="margin:0 0 12px 0;font-size:18px;font-weight:600;">Reset your password</h1>
        <p style="margin:0 0 16px 0;font-size:14px;line-height:1.5;">Hello {_esc(full_name)}, someone asked to reset the password for this admin account. The link works once and expires in 15 minutes.</p>
        <p style="margin:0 0 20px 0;"><a href="{_esc(reset_link)}" style="display:inline-block;background:#7A5C22;color:#FFFFFF;text-decoration:none;padding:10px 16px;border-radius:8px;font-size:14px;">Set a new password</a></p>
        <p style="margin:0;font-size:12px;color:#5B5953;line-height:1.5;">If you did not ask for this, ignore this email. Your password stays the same.</p>
      </div>
    </body></html>
    """
    success, err = await asyncio.to_thread(_send_smtp_sync, to_email, subject, html)
    await record_email_log(None, to_email, "password_reset", subject, "sent" if success else "queued_dev", err)
    return success


def _simple_email(title: str, body_html: str) -> str:
    return f"""
    <!DOCTYPE html>
    <html><head><meta charset="utf-8"></head>
    <body style="margin:0;padding:24px;background:#0B0B0C;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;color:#F7F5F0;">
      <div style="max-width:520px;margin:0 auto;background:#151517;border:1px solid #C5A46D;border-radius:12px;padding:28px;">
        <h1 style="margin:0 0 12px 0;font-size:20px;font-weight:600;color:#FFFFFF;">{_esc(title)}</h1>
        {body_html}
        <p style="margin:20px 0 0 0;font-size:12px;color:#A7A5A0;">Everest Executive Limo LLC · (929) 403-7867</p>
      </div>
    </body></html>
    """


async def send_customer_verification_email(to_email: str, full_name: str, code: str) -> bool:
    subject = f"{code} is your Everest Executive Limo verification code"
    html = _simple_email("Verify your email", f"""
        <p style="font-size:14px;line-height:1.5;">Hello {_esc(full_name)}, enter this code to verify your email address:</p>
        <p style="font-size:30px;letter-spacing:8px;font-weight:700;color:#C5A46D;margin:16px 0;">{_esc(code)}</p>
        <p style="font-size:13px;color:#A7A5A0;line-height:1.5;">The code expires in 15 minutes. If you did not create an account, ignore this email.</p>
    """)
    success, err = await asyncio.to_thread(_send_smtp_sync, to_email, subject, html)
    await record_email_log(None, to_email, "customer_verify", "Customer verification code", "sent" if success else "queued_dev", err)
    return success


async def send_customer_reset_email(to_email: str, full_name: str, reset_link: str) -> bool:
    subject = "Reset your Everest Executive Limo password"
    html = _simple_email("Reset your password", f"""
        <p style="font-size:14px;line-height:1.5;">Hello {_esc(full_name)}, use the button below to choose a new password. The link works once and expires in 30 minutes.</p>
        <p style="margin:20px 0;"><a href="{_esc(reset_link)}" style="display:inline-block;background:#C5A46D;color:#0B0B0C;text-decoration:none;padding:12px 18px;border-radius:8px;font-weight:600;">Choose a new password</a></p>
        <p style="font-size:13px;color:#A7A5A0;line-height:1.5;">If you did not ask for this, ignore this email. Your password stays the same.</p>
    """)
    success, err = await asyncio.to_thread(_send_smtp_sync, to_email, subject, html)
    await record_email_log(None, to_email, "customer_reset", subject, "sent" if success else "queued_dev", err)
    return success


async def send_customer_account_exists_email(to_email: str, full_name: str, login_link: str) -> bool:
    """Sent instead of an error when someone registers with an existing email (no account enumeration)."""
    subject = "You already have an Everest Executive Limo account"
    html = _simple_email("You already have an account", f"""
        <p style="font-size:14px;line-height:1.5;">Hello {_esc(full_name)}, someone tried to create a new account with this email. You already have one.</p>
        <p style="margin:20px 0;"><a href="{_esc(login_link)}" style="display:inline-block;background:#C5A46D;color:#0B0B0C;text-decoration:none;padding:12px 18px;border-radius:8px;font-weight:600;">Sign in</a></p>
        <p style="font-size:13px;color:#A7A5A0;line-height:1.5;">Forgot your password? Use "Forgot password" on the sign-in page. If this was not you, no action is needed.</p>
    """)
    success, err = await asyncio.to_thread(_send_smtp_sync, to_email, subject, html)
    await record_email_log(None, to_email, "customer_exists", subject, "sent" if success else "queued_dev", err)
    return success
