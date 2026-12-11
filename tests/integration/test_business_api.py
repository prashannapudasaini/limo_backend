"""
Integration tests against a real PostgreSQL built from db/baseline.sql + db/migrations.

Run with a disposable database:
    TEST_PGHOST=... TEST_PGPORT=... TEST_PGUSER=... TEST_PGPASSWORD=... TEST_PGDATABASE=... pytest -m integration
The database is wiped and rebuilt at the start. Never point this at production.
"""
import asyncio
import hashlib
import hmac
import json
import os
import subprocess
import time
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import asyncpg
import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
PG = {k: os.getenv(f"TEST_PG{k.upper()}") for k in ("host", "port", "user", "password", "database")}
if not PG["database"]:
    pytest.skip("TEST_PGDATABASE not set; integration tests skipped", allow_module_level=True)
if PG["database"] in ("everest_limo",) or "prod" in PG["database"]:
    pytest.exit("Refusing to run integration tests against a production-looking database")

TODAY = date.today()
PW = "correct-horse-battery-staple"


def _psql(sql_file=None, sql=None, db=None):
    env = {**os.environ, "PGPASSWORD": PG["password"] or ""}
    cmd = ["psql", "-q", "-v", "ON_ERROR_STOP=0", "-h", PG["host"], "-p", str(PG["port"]), "-U", PG["user"], "-d", db or PG["database"]]
    cmd += ["-f", str(sql_file)] if sql_file else ["-c", sql]
    subprocess.run(cmd, env=env, check=True, capture_output=True)


async def _setup_db():
    conn = await asyncpg.connect(host=PG["host"], port=int(PG["port"]), user=PG["user"], password=PG["password"], database="postgres")
    await conn.execute(f'DROP DATABASE IF EXISTS "{PG["database"]}" WITH (FORCE)')
    await conn.execute(f'CREATE DATABASE "{PG["database"]}"')
    await conn.close()
    _psql(sql_file=ROOT / "db" / "baseline.sql")
    os.environ.update({"PGHOST": PG["host"], "PGPORT": str(PG["port"]), "PGUSER": PG["user"], "PGPASSWORD": PG["password"] or "", "PGDATABASE": PG["database"]})
    from scripts.db_migrate import main as migrate
    await migrate(["up"])


@pytest.fixture(scope="module")
def db(client):
    """Swap the app's mocked pool for a real one created on the app's own event loop."""
    asyncio.run(_setup_db())
    import backend.db as dbm
    mocked = dbm.pool

    async def make_pool():
        return await asyncpg.create_pool(host=PG["host"], port=int(PG["port"]), user=PG["user"], password=PG["password"], database=PG["database"], min_size=1, max_size=4)

    dbm.pool = client.portal.call(make_pool)

    async def q(sql, *args):
        async with dbm.pool.acquire() as c:
            return await c.fetch(sql, *args)

    def run(sql, *args):
        return client.portal.call(q, sql, *args)

    from backend.utils.security import hash_password
    h = hash_password(PW)
    for email, name, role in [("owner@test.dev", "Olive Owner", "superadmin"), ("admin@test.dev", "Adam Admin", "manager"), ("dispatch@test.dev", "Dee Dispatch", "dispatcher")]:
        run("INSERT INTO users (email, password_hash, full_name, role, status, created_at) VALUES ($1,$2,$3,$4::user_role_enum,'active', now() - interval '1 day')", email, h, name, role)
    yield run
    client.portal.call(dbm.pool.close)
    dbm.pool = mocked


@pytest.fixture(autouse=True)
def _reset_rate_limits():
    from backend.utils.rate_limiter import rate_limiter
    rate_limiter._store.clear()


def login(client, email, password=PW):
    r = client.post("/api/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


XHR = {"X-Requested-With": "XMLHttpRequest"}
CUSTOMER_PW = "a long and private passphrase 42"


def sign_in_customer(client, email, name="Test Customer", phone="717-555-0123"):
    """Register and verify a customer through the real endpoints; leaves the session cookie on the client."""
    import backend.routers.customer_auth as cust_mod
    from backend.config import settings
    from backend.utils.rate_limiter import rate_limiter
    rate_limiter._store.clear()
    client.cookies.clear()
    codes = {}

    async def fake_send(to, full_name, code):
        codes["code"] = code
        return True

    with patch.object(cust_mod, "send_customer_verification_email", fake_send), patch.object(settings, "CHECK_BREACHED_PASSWORDS", False):
        r = client.post("/api/customer/register", json={"full_name": name, "email": email, "phone": phone, "password": CUSTOMER_PW}, headers=XHR)
        assert r.status_code == 202, r.text
        r = client.post("/api/customer/verify-email", json={"email": email, "code": codes["code"]}, headers=XHR)
        assert r.status_code == 200, r.text
    return XHR


def add_booking(run, name, email, d, t, status="Confirmed", fare=200, **kw):
    cols = {"full_name": name, "email": email, "phone": "717-555-0100", "pickup_location": "MDT", "dropoff_location": "Hershey",
            "pickup_date": d, "pickup_time": t, "status": status, "final_price": fare, "service_type": "Airport Transfer", **kw}
    keys = list(cols)
    casts = ["::booking_status_enum" if k == "status" else "" for k in keys]
    sql = f"INSERT INTO bookings ({', '.join(keys)}) VALUES ({', '.join(f'${i + 1}{c}' for i, c in enumerate(casts))}) RETURNING id, reference_code"
    return run(sql, *cols.values())[0]


# ------------------------------------------------------------------ roles
def test_role_gates(client, db):
    disp, adm, own = login(client, "dispatch@test.dev"), login(client, "admin@test.dev"), login(client, "owner@test.dev")
    assert client.get("/api/admin/overview", headers=disp).status_code == 200
    assert client.get("/api/admin/customers", headers=disp).status_code == 200
    assert client.get("/api/admin/payments", headers=disp).status_code == 403
    assert client.get("/api/admin/payments", headers=adm).status_code == 200
    assert client.get("/api/admin/reports/summary?from=2026-01-01&to=2026-12-31", headers=adm).status_code == 200
    assert client.get("/api/admin/team", headers=adm).status_code == 403
    assert client.get("/api/admin/team", headers=own).status_code == 200
    assert client.get("/api/admin/overview").status_code == 401


# ------------------------------------------------------------------ notifications
def test_public_booking_and_contact_create_notifications(client, db):
    adm = login(client, "admin@test.dev")
    before = client.get("/api/notifications/summary", headers=adm).json()["unread_by_type"].get("new_booking", 0)
    xhr = sign_in_customer(client, "nina@example.com", "Nina Public")
    r = client.post("/api/bookings", headers=xhr, json={
        "full_name": "Nina Public", "email": "nina@example.com", "phone": "717-555-0199",
        "pickup_location": "Harrisburg International (MDT)", "dropoff_location": "Hershey Hotel",
        "pickup_date": str(TODAY + timedelta(days=10)), "pickup_time": "09:30", "passengers": 2,
        "service_type": "Airport Transfer", "trip_type": "one_way",
        "final_price": 1, "payment_status": "paid",
    })
    assert r.status_code == 201, r.text
    s = client.get("/api/notifications/summary", headers=adm).json()
    assert s["unread_by_type"]["new_booking"] == before + 1
    assert any("Nina Public" in i["title"] for i in s["items"])

    assert client.post("/api/contact", json={"name": "Carl Contact", "email": "carl@example.com", "message": "Do you do weddings?"}).status_code in (200, 201)
    assert client.get("/api/notifications/summary", headers=adm).json()["unread_by_type"]["contact_message"] >= 1

    # read state is per user
    assert client.post("/api/notifications/read", json={"type": "new_booking"}, headers=adm).json()["marked"] >= 1
    assert client.get("/api/notifications/summary", headers=adm).json()["unread_by_type"].get("new_booking", 0) == 0
    disp = login(client, "dispatch@test.dev")
    assert client.get("/api/notifications/summary", headers=disp).json()["unread_by_type"]["new_booking"] >= 1


def test_notify_is_idempotent(client, db):
    from backend.utils.notifications import notify
    for _ in range(3):
        client.portal.call(lambda: notify("new_booking", "dup", event_key="test:dup"))
    assert db("SELECT count(*) AS n FROM notifications WHERE event_key = 'test:dup'")[0]["n"] == 1


# ------------------------------------------------------------------ calendar
def test_calendar_flags_overlapping_trips_only(client, db):
    d = TODAY + timedelta(days=20)
    a = add_booking(db, "Ann Overlap", "ann@example.com", d, __import__("datetime").time(10, 0))
    b = add_booking(db, "Ben Overlap", "ben@example.com", d, __import__("datetime").time(11, 30))
    c = add_booking(db, "Cal Later", "cal@example.com", d, __import__("datetime").time(16, 0))
    add_booking(db, "Dan Cancelled", "dan@example.com", d, __import__("datetime").time(10, 15), status="Cancelled")
    r = client.get(f"/api/admin/calendar?from={d}&to={d}", headers=login(client, "dispatch@test.dev")).json()
    pairs = {tuple(sorted(p)) for p in r["conflicts"]}
    assert tuple(sorted([a["id"], b["id"]])) in pairs
    assert not any(c["id"] in p for p in pairs)
    assert all(x["status"] != "Cancelled" for x in r["bookings"])


# ------------------------------------------------------------------ customers / reports
def test_customers_group_by_email_case_insensitive(client, db):
    past = TODAY - timedelta(days=40)
    add_booking(db, "Rita Repeat", "Rita@Example.com", past, __import__("datetime").time(8, 0), status="Completed", fare=300)
    add_booking(db, "Rita Repeat", "rita@example.com", past + timedelta(days=5), __import__("datetime").time(8, 0), status="Completed", fare=200)
    adm = login(client, "admin@test.dev")
    rows = client.get("/api/admin/customers?q=rita", headers=adm).json()["customers"]
    assert len(rows) == 1 and rows[0]["trips"] == 2 and float(rows[0]["total_spend"]) == 500.0
    detail = client.get("/api/admin/customers/detail?email=RITA@example.com", headers=adm).json()
    assert len(detail["bookings"]) == 2

    rep = client.get(f"/api/admin/reports/summary?from={past - timedelta(days=1)}&to={TODAY}", headers=adm).json()
    assert float(rep["totals"]["revenue"]) >= 500.0
    assert sum(m["trips"] for m in rep["revenue_by_month"]) >= 2


# ------------------------------------------------------------------ password reset
def test_password_reset_flow_revokes_old_sessions(client, db):
    old = login(client, "dispatch@test.dev")
    assert client.get("/api/auth/me", headers=old).status_code == 200
    sent = {}

    async def fake_send(to, name, link):
        sent["link"] = link
        return True

    with patch("backend.routers.auth.send_password_reset_email", fake_send):
        r = client.post("/api/auth/forgot-password", json={"email": "DISPATCH@test.dev"})
        r_unknown = client.post("/api/auth/forgot-password", json={"email": "nobody@test.dev"})
    assert r.json() == r_unknown.json()  # same reply either way
    token = sent["link"].split("token=")[1]
    stored = db("SELECT password_reset_token FROM users WHERE email='dispatch@test.dev'")[0]["password_reset_token"]
    assert stored == hashlib.sha256(token.encode()).hexdigest() and token not in stored

    time.sleep(1.1)  # iat has 1-second resolution
    new_pw = "a-brand-new-password-42"
    assert client.post("/api/auth/reset-password", json={"token": token, "new_password": new_pw}).status_code == 200
    assert client.post("/api/auth/reset-password", json={"token": token, "new_password": new_pw}).status_code == 400  # single use
    assert client.get("/api/auth/me", headers=old).status_code == 401  # old session revoked
    assert client.post("/api/auth/login", json={"email": "dispatch@test.dev", "password": PW}).status_code == 401
    login(client, "dispatch@test.dev", new_pw)
    db("UPDATE users SET password_hash=(SELECT password_hash FROM users WHERE email='owner@test.dev') WHERE email='dispatch@test.dev'")


def test_expired_reset_token_rejected(client, db):
    token = "expired-token-value-abcdefghijklmnop"
    db("UPDATE users SET password_reset_token=$1, password_reset_expires=now() - interval '1 minute' WHERE email='admin@test.dev'",
       hashlib.sha256(token.encode()).hexdigest())
    assert client.post("/api/auth/reset-password", json={"token": token, "new_password": "whatever-long-pass"}).status_code == 400


# ------------------------------------------------------------------ team
def test_team_management(client, db):
    own = login(client, "owner@test.dev")
    r = client.post("/api/admin/team", headers=own, json={"full_name": "Sam Driver", "email": "sam@test.dev", "role": "dispatcher", "password": "temporary-pass-123"})
    assert r.status_code == 201, r.text
    sam_id = r.json()["id"]
    assert client.post("/api/admin/team", headers=own, json={"full_name": "Sam Again", "email": "SAM@test.dev", "role": "dispatcher", "password": "temporary-pass-123"}).status_code == 409
    assert client.post("/api/admin/team", headers=own, json={"full_name": "Evil", "email": "evil@test.dev", "role": "superadmin", "password": "temporary-pass-123"}).status_code == 422
    owner_id = db("SELECT id FROM users WHERE email='owner@test.dev'")[0]["id"]
    assert client.patch(f"/api/admin/team/{owner_id}", headers=own, json={"status": "suspended"}).status_code == 400

    sam = login(client, "sam@test.dev", "temporary-pass-123")
    assert client.patch(f"/api/admin/team/{sam_id}", headers=own, json={"status": "suspended"}).status_code == 200
    assert client.get("/api/auth/me", headers=sam).status_code == 401  # suspended users are signed out


# ------------------------------------------------------------------ stripe webhook
def test_stripe_webhook_is_idempotent(client, db):
    from backend.config import settings
    secret = "whsec_test_" + "x" * 24
    bk = add_booking(db, "Pat Payer", "pat@example.com", TODAY + timedelta(days=3), __import__("datetime").time(9, 0), fare=250)
    event = {"id": "evt_test_123", "type": "checkout.session.completed", "data": {"object": {
        "id": "cs_test_1", "payment_intent": "pi_test_1", "amount_total": 25000, "currency": "usd", "payment_status": "paid",
        "metadata": {"reference_code": bk["reference_code"], "payment_scope": "transportation_fare"}}}}
    payload = json.dumps(event)

    def signed():
        t = int(time.time())
        sig = hmac.new(secret.encode(), f"{t}.{payload}".encode(), hashlib.sha256).hexdigest()
        return {"stripe-signature": f"t={t},v1={sig}", "content-type": "application/json"}

    with patch.object(settings, "STRIPE_WEBHOOK_SECRET", secret):
        assert client.post("/api/payments/webhook", content=payload, headers={"stripe-signature": "t=1,v1=bad"}).status_code == 400
        r1 = client.post("/api/payments/webhook", content=payload, headers=signed())
        r2 = client.post("/api/payments/webhook", content=payload, headers=signed())
    assert r1.status_code == 200 and r1.json() == {"received": True}
    assert r2.json().get("duplicate") is True
    row = db("SELECT payment_status, total_charged FROM bookings WHERE id=$1", bk["id"])[0]
    assert row["payment_status"] == "paid" and float(row["total_charged"]) == 250.0
    assert db("SELECT count(*) AS n FROM payment_events WHERE stripe_event_id='evt_test_123'")[0]["n"] == 1
    assert db("SELECT count(*) AS n FROM notifications WHERE event_key='stripe:evt_test_123'")[0]["n"] == 1


# ------------------------------------------------------------------ stretch limousine
def test_stretch_limo_booking_is_custom_quote(client, db):
    xhr = sign_in_customer(client, "wes@example.com", "Wes Wedding")
    r = client.post("/api/bookings", headers=xhr, json={
        "full_name": "Wes Wedding", "email": "wes@example.com", "phone": "717-555-0142",
        "pickup_location": "Hershey Hotel", "dropoff_location": "Lancaster venue",
        "pickup_date": str(TODAY + timedelta(days=30)), "pickup_time": "15:00", "passengers": 8,
        "service_type": "Weddings", "trip_type": "one_way",
        "vehicle_preference": "Cadillac Escalade Stretch Limousine", "estimated_quote": 1,
    })
    assert r.status_code == 201, r.text
    row = db("SELECT estimated_quote, transportation_fare, vehicle_preference FROM bookings WHERE reference_code=$1", r.json()["reference_code"])[0]
    assert row["estimated_quote"] is None and row["transportation_fare"] is None
    assert row["vehicle_preference"] == "Cadillac Escalade Stretch Limousine"


# ------------------------------------------------------------------ card gratuity
def test_card_gratuity_checkout_and_webhook(client, db):
    from backend.config import settings
    import backend.routers.bookings as bk_mod
    secret = "whsec_test_" + "y" * 24
    import datetime as _dt
    bk = add_booking(db, "Gale Tipper", "gale@example.com", TODAY - timedelta(days=1), _dt.time(10, 0), status="Completed", fare=400)
    ref = bk["reference_code"]
    xhr = sign_in_customer(client, "gale@example.com", "Gale Tipper")
    sent = []

    async def fake_email(booking, amount, method_label="card"):
        sent.append(amount)

    def fake_session(booking, amount, grat_ref):
        assert amount == 80.0  # 20% of the stored fare, never taken from the request
        return {"id": "cs_grat_1", "url": "https://checkout.stripe.test/c/pay/cs_grat_1"}

    import backend.routers.payments as pay_mod
    with patch.object(bk_mod, "create_gratuity_session", fake_session), patch.object(pay_mod, "send_gratuity_thanks_email", fake_email):
        r = client.post(f"/api/bookings/{ref}/gratuity", headers=xhr, json={"gratuity_method": "card", "gratuity_percentage": 20, "transportation_fare": 1})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["checkout_url"].startswith("https://checkout.stripe.test/")
        assert body["gratuity_payment_status"] == "pending"
        # Nothing is counted or written to the booking until Stripe confirms.
        assert body["total_combined_receipt"] == body["total_company_charges"] == 400.0
        assert float(db("SELECT coalesce(gratuity_amount,0) AS g FROM bookings WHERE id=$1", bk["id"])[0]["g"]) == 0.0
        assert client.post(f"/api/bookings/{ref}/gratuity", headers=xhr, json={"gratuity_method": "cash", "gratuity_percentage": 15}).status_code == 409

        event = {"id": "evt_grat_1", "type": "checkout.session.completed", "data": {"object": {
            "id": "cs_grat_1", "payment_intent": "pi_grat_1", "amount_total": 8000, "currency": "usd", "payment_status": "paid",
            "metadata": {"reference_code": ref, "payment_scope": "driver_gratuity"}}}}
        payload = json.dumps(event)

        def signed():
            t = int(time.time())
            sig = hmac.new(secret.encode(), f"{t}.{payload}".encode(), hashlib.sha256).hexdigest()
            return {"stripe-signature": f"t={t},v1={sig}", "content-type": "application/json"}

        with patch.object(settings, "STRIPE_WEBHOOK_SECRET", secret):
            assert client.post("/api/payments/webhook", content=payload, headers=signed()).status_code == 200
            assert client.post("/api/payments/webhook", content=payload, headers=signed()).json().get("duplicate") is True

    assert sent == [80.0]  # thank-you email sent once
    g = db("SELECT payment_status, stripe_payment_intent FROM driver_gratuities WHERE stripe_session_id='cs_grat_1'")[0]
    assert g["payment_status"] == "paid" and g["stripe_payment_intent"] == "pi_grat_1"
    row = db("SELECT payment_status, gratuity_amount, gratuity_method FROM bookings WHERE id=$1", bk["id"])[0]
    assert float(row["gratuity_amount"]) == 80.0 and row["gratuity_method"] == "card"
    assert row["payment_status"] != "paid"  # the fare payment status is untouched by a gratuity
    rc = client.get(f"/api/bookings/{ref}/receipt").json()
    assert rc["total_company_charges"] == 400.0 and rc["gratuity_amount"] == 80.0 and rc["total_combined_receipt"] == 480.0


def test_card_gratuity_expired_session_frees_the_trip(client, db):
    from backend.config import settings
    import backend.routers.bookings as bk_mod
    import datetime as _dt
    secret = "whsec_test_" + "z" * 24
    bk = add_booking(db, "Ed Expire", "ed@example.com", TODAY - timedelta(days=1), _dt.time(11, 0), status="Completed", fare=300)
    ref = bk["reference_code"]
    xhr = sign_in_customer(client, "ed@example.com", "Ed Expire")
    with patch.object(bk_mod, "create_gratuity_session", lambda b, a, g: {"id": "cs_grat_2", "url": "https://checkout.stripe.test/x"}):
        assert client.post(f"/api/bookings/{ref}/gratuity", headers=xhr, json={"gratuity_method": "card", "gratuity_percentage": 18}).status_code == 200
    payload = json.dumps({"id": "evt_grat_2", "type": "checkout.session.expired", "data": {"object": {
        "id": "cs_grat_2", "metadata": {"reference_code": ref, "payment_scope": "driver_gratuity"}}}})
    t = int(time.time())
    sig = hmac.new(secret.encode(), f"{t}.{payload}".encode(), hashlib.sha256).hexdigest()
    with patch.object(settings, "STRIPE_WEBHOOK_SECRET", secret):
        assert client.post("/api/payments/webhook", content=payload, headers={"stripe-signature": f"t={t},v1={sig}", "content-type": "application/json"}).status_code == 200
    assert db("SELECT payment_status FROM driver_gratuities WHERE stripe_session_id='cs_grat_2'")[0]["payment_status"] == "cancelled"
    # The customer can choose again, and a cancelled attempt never shows on the receipt.
    assert client.post(f"/api/bookings/{ref}/gratuity", headers=xhr, json={"gratuity_method": "cash", "gratuity_percentage": 20}).status_code == 200


# ------------------------------------------------------------------ client IP
def test_forwarded_for_ignored_from_untrusted_peer():
    from starlette.requests import Request
    from backend.utils.rate_limiter import get_client_ip
    req = Request({"type": "http", "client": ("203.0.113.9", 1234), "headers": [(b"x-forwarded-for", b"1.2.3.4")]})
    assert get_client_ip(req) == "203.0.113.9"
    proxied = Request({"type": "http", "client": ("127.0.0.1", 1234), "headers": [(b"x-forwarded-for", b"6.6.6.6, 198.51.100.7")]})
    assert get_client_ip(proxied) == "198.51.100.7"
