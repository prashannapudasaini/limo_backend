"""Integration tests: customer accounts, sessions, login-required booking and Zelle payments."""
import re
from datetime import time as T, timedelta
from unittest.mock import patch

import pytest

from tests.integration.test_business_api import (
    CUSTOMER_PW, TODAY, XHR, add_booking, login, sign_in_customer,
)

pytestmark = pytest.mark.integration


def _booking_payload(**kw):
    return {
        "full_name": "Pat Passenger", "email": "pat@example.com", "phone": "717-555-0111",
        "pickup_location": "Hershey Hotel", "dropoff_location": "Harrisburg International (MDT)",
        "pickup_date": str(TODAY + timedelta(days=14)), "pickup_time": "08:00", "passengers": 2,
        "service_type": "Airport Transfer", "trip_type": "one_way", **kw,
    }


def _clear_limits():
    from backend.utils.rate_limiter import rate_limiter
    rate_limiter._store.clear()


# ------------------------------------------------------------------ registration and verification
def test_register_verify_sets_secure_session_cookie(client, db):
    import backend.routers.customer_auth as cust
    from backend.config import settings
    _clear_limits()
    client.cookies.clear()
    codes = {}

    async def fake(to, name, code):
        codes["code"] = code
        return True

    with patch.object(cust, "send_customer_verification_email", fake), patch.object(settings, "CHECK_BREACHED_PASSWORDS", False):
        r = client.post("/api/customer/register", headers=XHR, json={"full_name": "Ana Account", "email": "Ana@Example.com", "password": CUSTOMER_PW})
        assert r.status_code == 202
        assert client.get("/api/customer/me").status_code == 401  # not signed in until verified
        bad = client.post("/api/customer/verify-email", headers=XHR, json={"email": "ana@example.com", "code": "000000" if codes["code"] != "000000" else "111111"})
        assert bad.status_code == 400
        r = client.post("/api/customer/verify-email", headers=XHR, json={"email": "ana@example.com", "code": codes["code"]})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/" in cookie
    me = client.get("/api/customer/me").json()["customer"]
    assert me["email"] == "ana@example.com" and me["email_verified"] is True
    # the code is single use
    assert client.post("/api/customer/verify-email", headers=XHR, json={"email": "ana@example.com", "code": codes["code"]}).status_code == 400
    # only a hash of the session token is stored
    token = client.cookies.get("everest_session")
    stored = db("SELECT token_hash FROM customer_sessions WHERE revoked_at IS NULL")
    assert token and all(token not in r["token_hash"] for r in stored)


def test_register_existing_email_gives_same_answer(client, db):
    import backend.routers.customer_auth as cust
    from backend.config import settings
    sign_in_customer(client, "dup@example.com")
    _clear_limits()
    sent = {"exists": 0, "code": 0}

    async def exists(*a):
        sent["exists"] += 1
        return True

    async def code(*a):
        sent["code"] += 1
        return True

    with patch.object(cust, "send_customer_account_exists_email", exists), patch.object(cust, "send_customer_verification_email", code), \
            patch.object(settings, "CHECK_BREACHED_PASSWORDS", False):
        r = client.post("/api/customer/register", headers=XHR, json={"full_name": "Someone Else", "email": "dup@example.com", "password": "another long passphrase 99"})
    assert r.status_code == 202 and r.json()["status"] == "verification_sent"
    assert sent == {"exists": 1, "code": 0}
    # the existing password still works; the attacker's does not
    client.cookies.clear()
    assert client.post("/api/customer/login", headers=XHR, json={"email": "dup@example.com", "password": CUSTOMER_PW}).status_code == 200
    client.cookies.clear()
    assert client.post("/api/customer/login", headers=XHR, json={"email": "dup@example.com", "password": "another long passphrase 99"}).status_code == 401


@pytest.mark.parametrize("pw,fragment", [
    ("short1", "at least"),
    ("passwordpassword", "too common"),
    ("my name is weakuser forever", "email"),
])
def test_password_policy(client, db, pw, fragment):
    from backend.config import settings
    _clear_limits()
    with patch.object(settings, "CHECK_BREACHED_PASSWORDS", False):
        r = client.post("/api/customer/register", headers=XHR, json={"full_name": "Weak User", "email": "weakuser@example.com", "password": pw})
    assert r.status_code == 400 and fragment in r.json()["detail"]


def test_breached_password_rejected(client, db):
    import backend.routers.customer_auth as cust
    _clear_limits()

    async def breached(_pw):
        return True

    with patch.object(cust.ca, "is_breached_password", breached):
        r = client.post("/api/customer/register", headers=XHR, json={"full_name": "Breach Person", "email": "breach@example.com", "password": "long enough but leaked"})
    assert r.status_code == 400 and "breach" in r.json()["detail"]


# ------------------------------------------------------------------ login, lockout, logout, timeouts
def test_login_errors_are_generic_and_throttled(client, db):
    sign_in_customer(client, "lock@example.com")
    _clear_limits()
    client.cookies.clear()
    wrong = client.post("/api/customer/login", headers=XHR, json={"email": "lock@example.com", "password": "wrong wrong wrong"})
    unknown = client.post("/api/customer/login", headers=XHR, json={"email": "nobody@example.com", "password": "wrong wrong wrong"})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["detail"] == unknown.json()["detail"]
    codes = [client.post("/api/customer/login", headers=XHR, json={"email": "lock@example.com", "password": "x"}).status_code for _ in range(8)]
    assert 429 in codes
    # the throttle also blocks the right password until the window passes
    assert client.post("/api/customer/login", headers=XHR, json={"email": "lock@example.com", "password": CUSTOMER_PW}).status_code == 429


def test_login_rotates_session_and_logout_kills_it_server_side(client, db):
    sign_in_customer(client, "rot@example.com")
    first = client.cookies.get("everest_session")
    _clear_limits()
    r = client.post("/api/customer/login", headers=XHR, json={"email": "rot@example.com", "password": CUSTOMER_PW})
    assert r.status_code == 200
    second = client.cookies.get("everest_session")
    assert second and second != first
    client.cookies.clear()
    client.cookies.set("everest_session", first)
    assert client.get("/api/customer/me").status_code == 401  # pre-login session no longer valid
    client.cookies.clear()
    client.cookies.set("everest_session", second)
    assert client.post("/api/customer/logout", headers=XHR).status_code == 200
    client.cookies.set("everest_session", second)  # replay the old cookie
    assert client.get("/api/customer/me").status_code == 401


def test_idle_timeout_enforced_on_server(client, db):
    sign_in_customer(client, "idle@example.com")
    assert client.get("/api/customer/me").status_code == 200
    db("UPDATE customer_sessions SET last_seen_at = now() - interval '3 hours' WHERE customer_id = (SELECT id FROM customers WHERE email = 'idle@example.com')")
    assert client.get("/api/customer/me").status_code == 401


def test_password_reset_revokes_sessions_and_verifies_email(client, db):
    import backend.routers.customer_auth as cust
    from backend.config import settings
    sign_in_customer(client, "reset@example.com")
    old = client.cookies.get("everest_session")
    _clear_limits()
    links = {}

    async def fake(to, name, link):
        links["link"] = link
        return True

    with patch.object(cust, "send_customer_reset_email", fake):
        assert client.post("/api/customer/forgot-password", headers=XHR, json={"email": "reset@example.com"}).status_code == 202
        assert client.post("/api/customer/forgot-password", headers=XHR, json={"email": "ghost@example.com"}).status_code == 202
    token = re.search(r"token=([^&]+)", links["link"]).group(1)
    with patch.object(settings, "CHECK_BREACHED_PASSWORDS", False):
        assert client.post("/api/customer/reset-password", headers=XHR, json={"email": "reset@example.com", "token": "x" * 30, "password": "a brand new passphrase 7"}).status_code == 400
        r = client.post("/api/customer/reset-password", headers=XHR, json={"email": "reset@example.com", "token": token, "password": "a brand new passphrase 7"})
        assert r.status_code == 200
        # single use
        assert client.post("/api/customer/reset-password", headers=XHR, json={"email": "reset@example.com", "token": token, "password": "a brand new passphrase 8"}).status_code == 400
    client.cookies.clear()
    client.cookies.set("everest_session", old)
    assert client.get("/api/customer/me").status_code == 401  # old device signed out
    client.cookies.clear()
    _clear_limits()
    assert client.post("/api/customer/login", headers=XHR, json={"email": "reset@example.com", "password": "a brand new passphrase 7"}).status_code == 200


def test_csrf_header_and_origin_required(client, db):
    sign_in_customer(client, "csrf@example.com")
    assert client.post("/api/customer/logout").status_code == 403
    assert client.post("/api/customer/logout", headers={**XHR, "Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/bookings", json=_booking_payload()).status_code == 403
    assert client.get("/api/customer/me").status_code == 200  # still signed in


# ------------------------------------------------------------------ booking requires an account
def test_booking_requires_verified_login_and_links_to_customer(client, db):
    _clear_limits()
    client.cookies.clear()
    assert client.post("/api/bookings", headers=XHR, json=_booking_payload()).status_code == 401
    sign_in_customer(client, "pat@example.com", "Pat Passenger")
    r = client.post("/api/bookings", headers=XHR, json=_booking_payload())
    assert r.status_code == 201, r.text
    ref = r.json()["reference_code"]
    row = db("SELECT c.email FROM bookings b JOIN customers c ON c.id = b.customer_id WHERE b.reference_code = $1", ref)
    assert row[0]["email"] == "pat@example.com"
    mine = client.get("/api/customer/bookings").json()["bookings"]
    assert any(b["reference_code"] == ref for b in mine)


def test_unverified_customer_cannot_book(client, db):
    import backend.routers.customer_auth as cust
    from backend.config import settings
    sign_in_customer(client, "unv@example.com")
    db("UPDATE customers SET email_verified_at = NULL WHERE email = 'unv@example.com'")
    assert client.post("/api/bookings", headers=XHR, json=_booking_payload()).status_code == 403
    assert cust  # keep import for patch symmetry
    assert settings


def test_customers_cannot_see_each_others_bookings(client, db):
    sign_in_customer(client, "owner1@example.com")
    ref = client.post("/api/bookings", headers=XHR, json=_booking_payload(email="owner1@example.com")).json()["reference_code"]
    assert client.get(f"/api/bookings/{ref}/receipt").status_code == 200
    sign_in_customer(client, "intruder@example.com")
    assert client.get(f"/api/bookings/{ref}/receipt").status_code == 404
    assert client.get(f"/api/bookings/{ref}").status_code == 404
    assert client.get(f"/api/payments/zelle/{ref}").status_code == 404
    client.cookies.clear()
    assert client.get(f"/api/bookings/{ref}/receipt").status_code == 401


def test_legacy_booking_is_claimed_by_verified_owner(client, db):
    bk = add_booking(db, "Lee Legacy", "legacy@example.com", TODAY + timedelta(days=5), T(10, 0))
    sign_in_customer(client, "legacy@example.com", "Lee Legacy")
    assert client.get(f"/api/bookings/{bk['reference_code']}/receipt").status_code == 200
    assert db("SELECT customer_id FROM bookings WHERE id = $1", bk["id"])[0]["customer_id"] is not None


# ------------------------------------------------------------------ Zelle
def test_zelle_flow_customer_reports_staff_confirms(client, db):
    from backend.config import settings
    bk = add_booking(db, "Zoe Zelle", "zoe@example.com", TODAY + timedelta(days=7), T(12, 0), fare=375)
    ref = bk["reference_code"]
    sign_in_customer(client, "zoe@example.com", "Zoe Zelle")
    with patch.object(settings, "ZELLE_RECIPIENT", "pay@rideeverest.test"):
        info = client.get(f"/api/payments/zelle/{ref}").json()
        assert info["amount"] == 375.0 and info["memo"] == ref and info["recipient"] == "pay@rideeverest.test"
        r = client.post(f"/api/payments/zelle/{ref}/sent", headers=XHR, json={"confirmation": "ABC123<script>"})
        assert r.status_code == 200 and r.json()["payment_status"] == "zelle_pending_verification"
        row = db("SELECT payment_status, zelle_confirmation FROM bookings WHERE id = $1", bk["id"])[0]
        assert row["payment_status"] == "zelle_pending_verification" and row["zelle_confirmation"] == "ABC123script"
        # a customer cannot mark it paid themselves
        assert client.post(f"/api/payments/zelle/{ref}/review", headers=XHR, json={"received": True}).status_code == 401
        adm = login(client, "admin@test.dev")
        r = client.post(f"/api/payments/zelle/{ref}/review", headers=adm, json={"received": True})
        assert r.status_code == 200 and r.json()["payment_status"] == "paid"
        assert client.post(f"/api/payments/zelle/{ref}/review", headers=adm, json={"received": True}).status_code == 409
        assert client.post(f"/api/payments/zelle/{ref}/sent", headers=XHR, json={}).status_code == 409
    row = db("SELECT total_charged, payment_reference FROM bookings WHERE id = $1", bk["id"])[0]
    assert float(row["total_charged"]) == 375.0 and row["payment_reference"] == "ABC123script"


def test_zelle_needs_a_final_fare(client, db):
    bk = add_booking(db, "Sam Stretch", "sam@example.com", TODAY + timedelta(days=9), T(18, 0), fare=None)
    sign_in_customer(client, "sam@example.com", "Sam Stretch")
    assert client.get(f"/api/payments/zelle/{bk['reference_code']}").status_code == 409


def test_zelle_not_received_can_be_reported_again(client, db):
    bk = add_booking(db, "Nia NotYet", "nia@example.com", TODAY + timedelta(days=8), T(9, 0), fare=200)
    ref = bk["reference_code"]
    sign_in_customer(client, "nia@example.com", "Nia NotYet")
    assert client.post(f"/api/payments/zelle/{ref}/sent", headers=XHR, json={}).status_code == 200
    adm = login(client, "admin@test.dev")
    assert client.post(f"/api/payments/zelle/{ref}/review", headers=adm, json={"received": False}).json()["payment_status"] == "zelle_not_received"
    assert client.post(f"/api/payments/zelle/{ref}/sent", headers=XHR, json={}).status_code == 200
