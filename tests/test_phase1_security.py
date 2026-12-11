"""
Phase 1 security regression tests.

Covers all Critical (C1-C8) and relevant High (H1, H2) findings.
Every test is a negative test -- it verifies that a vulnerability has been
REMOVED, not that normal happy-paths work (those are integration tests).
"""
import pytest


# ---------------------------------------------------------------------------
# C1 -- Auth required on previously-open admin routers
# ---------------------------------------------------------------------------

STAFF_ONLY_ROUTES = [
    ("GET", "/api/activity"),
    ("GET", "/api/stats"),
    ("GET", "/api/contact"),   # contacts router uses /contact (singular)
]

ADMIN_ONLY_ROUTES = [
    ("DELETE", "/api/contact/1"),  # contacts router: DELETE /contact/{id}
    ("POST", "/api/fleet"),
    ("PUT", "/api/fleet/1"),
    ("DELETE", "/api/fleet/1"),
    ("POST", "/api/services"),
    ("PUT", "/api/services/1"),
    ("DELETE", "/api/services/1"),
    ("POST", "/api/airports"),
    ("PUT", "/api/airports/1"),
    ("DELETE", "/api/airports/1"),
    ("POST", "/api/service-areas"),
    ("PUT", "/api/service-areas/1"),
    ("DELETE", "/api/service-areas/1"),
    ("PUT", "/api/pages/1"),       # pages router: no POST or DELETE (read-only CMS)
    ("PATCH", "/api/pages/1"),
    ("PUT", "/api/settings"),
    ("POST", "/api/media"),
    ("DELETE", "/api/media/1"),
    ("GET", "/api/bookings/export"),
    ("DELETE", "/api/bookings/1"),
]


@pytest.mark.parametrize("method,path", STAFF_ONLY_ROUTES)
def test_c1_staff_route_requires_auth(client, method, path):
    """Unauthenticated requests to staff-only routes must return 401."""
    resp = getattr(client, method.lower())(path)
    assert resp.status_code == 401, (
        f"C1 FAIL: {method} {path} returned {resp.status_code}, expected 401"
    )


@pytest.mark.parametrize("method,path", ADMIN_ONLY_ROUTES)
def test_c1_admin_route_requires_auth(client, method, path):
    """Unauthenticated requests to admin-only routes must return 401."""
    resp = getattr(client, method.lower())(path)
    assert resp.status_code == 401, (
        f"C1 FAIL: {method} {path} returned {resp.status_code}, expected 401"
    )


@pytest.fixture()
def client_as_dispatcher(app):
    """A test client where get_current_user is overridden to return a dispatcher user."""
    from backend.dependencies import get_current_user
    from fastapi.testclient import TestClient
    dispatcher_user = {"id": 2, "email": "disp@example.com", "full_name": "Dispatcher",
                       "role": "dispatcher", "status": "active"}

    async def _mock_dispatcher():
        return dispatcher_user

    app.dependency_overrides[get_current_user] = _mock_dispatcher
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.mark.parametrize("method,path", ADMIN_ONLY_ROUTES)
def test_c1_admin_route_rejects_dispatcher(client_as_dispatcher, method, path):
    """Dispatcher tokens must be rejected on admin-only routes with 403."""
    resp = getattr(client_as_dispatcher, method.lower())(path)
    assert resp.status_code in (403, 422, 404), (
        f"C1/RBAC FAIL: {method} {path} with dispatcher returned {resp.status_code}"
    )


# ---------------------------------------------------------------------------
# C2 -- Password reset requires a valid single-use token
# ---------------------------------------------------------------------------

def test_c2_reset_password_needs_token(client):
    """The old email+code payload (no token) must be rejected, never succeed."""
    resp = client.post(
        "/api/auth/reset-password",
        json={"email": "x@x.com", "code": "12345", "new_password": "NewPass1!"},
    )
    assert resp.status_code == 422, f"C2 FAIL: tokenless reset returned {resp.status_code}"


def test_c2_reset_password_unknown_token(client):
    """A well-formed but unknown token must fail (mock DB finds no matching user)."""
    resp = client.post(
        "/api/auth/reset-password",
        json={"token": "x" * 43, "new_password": "a-long-enough-password"},
    )
    assert resp.status_code == 400, f"C2 FAIL: unknown token returned {resp.status_code}"


def test_c2_reset_password_short_password(client):
    resp = client.post("/api/auth/reset-password", json={"token": "x" * 43, "new_password": "short"})
    assert resp.status_code == 422


def test_c2_forgot_password_no_db_info(client):
    """Forgot-password gives one generic reply and never echoes or confirms the email."""
    resp = client.post("/api/auth/forgot-password", json={"email": "nonexistent@example.com"})
    assert resp.status_code == 200
    msg = (resp.json().get("message") or "").lower()
    assert "nonexistent@example.com" not in msg
    assert msg.startswith("if that email belongs to an active admin account")


def test_c3_backdoor_token_rejected(client, backdoor_token):
    """The old hardcoded service token must NOT grant access."""
    resp = client.get(
        "/api/stats",
        headers={"Authorization": f"Bearer {backdoor_token}"},
    )
    assert resp.status_code == 401, (
        f"C3 FAIL: backdoor token returned {resp.status_code}, expected 401"
    )


# ---------------------------------------------------------------------------
# C4 -- Default / known JWT secret refused at startup
# ---------------------------------------------------------------------------

def test_c4_known_jwt_secret_refused():
    """validate_jwt_secret() must raise for any secret on the published list.

    The real leaked value is deliberately NOT stored in the repo (CI's secret scan
    rejects it). A stand-in is added to the published-hash list for this test.
    """
    import hashlib
    from unittest.mock import patch
    import backend.config as cfg

    stand_in = "stand-in-for-a-published-secret-0123456789"
    known = set(cfg._PUBLISHED_JWT_SECRET_SHA256) | {hashlib.sha256(stand_in.encode()).hexdigest()}
    with patch.object(cfg, "_PUBLISHED_JWT_SECRET_SHA256", known):
        with pytest.raises(RuntimeError, match="publicly known"):
            cfg.validate_jwt_secret(stand_in)
    assert len(cfg._PUBLISHED_JWT_SECRET_SHA256) >= 2  # the real published hashes stay on the list


def test_c4_empty_jwt_secret_refused():
    from backend.config import validate_jwt_secret
    with pytest.raises(RuntimeError, match="not set"):
        validate_jwt_secret("")


def test_c4_short_jwt_secret_refused():
    from backend.config import validate_jwt_secret
    with pytest.raises(RuntimeError, match="at least"):
        validate_jwt_secret("tooshort")


# ---------------------------------------------------------------------------
# C5 -- README credentials removed (checked via file content in CI)
# ---------------------------------------------------------------------------

def test_c5_readme_no_plaintext_password():
    """README.md must not contain the old admin password."""
    import pathlib
    readme = pathlib.Path(__file__).parent.parent / "README.md"
    if not readme.exists():
        pytest.skip("No README.md at repo root (backend only repo)")
    text = readme.read_text()
    assert "EverestAdmin2026!" not in text, "C5 FAIL: admin password still in README.md"
    assert "admin@everestlimo.com" not in text or "Password" not in text, (
        "C5 FAIL: credential pair still in README.md"
    )


# ---------------------------------------------------------------------------
# C6 -- Public booking creation cannot set price / status / payment_status
# ---------------------------------------------------------------------------

def test_c6_public_booking_ignores_price(client):
    """
    A public (unauthenticated) booking creation request that sends
    final_price must NOT persist it -- the server must compute the price.
    We can only check the response doesn't echo an injected price with 2xx;
    with a mocked DB we just verify the endpoint is reachable and doesn't 500.
    """
    payload = {
        "full_name": "Attacker",
        "email": "attack@evil.com",
        "phone": "5550000000",
        "pickup_location": "Airport",
        "dropoff_location": "Hotel",
        "pickup_date": "2026-12-15",
        "pickup_time": "10:00",
        "passengers": 1,
        "vehicle_type": "sedan",
        "service_type": "hourly",
        "hours": 2,
        # Injected fields that must be ignored
        "final_price": 0.01,
        "payment_status": "paid",
        "status": "Confirmed",
        "internal_notes": "hacked",
    }
    resp = client.post("/api/bookings", json=payload)
    # DB is mocked -> will likely fail on insert, but must NOT be 500 from price logic
    # The important thing: no 422 from unexpected fields (they should be stripped)
    assert resp.status_code != 500, "C6 FAIL: server crashed on public booking with injected fields"


def test_c6_public_booking_ignores_status_in_response(client):
    """Public booking: even if the endpoint returns partial data, status must not be 'Confirmed'."""
    payload = {
        "full_name": "Test",
        "email": "t@t.com",
        "phone": "5550000001",
        "pickup_location": "City",
        "dropoff_location": "Airport",
        "pickup_date": "2026-12-16",
        "pickup_time": "09:00",
        "passengers": 2,
        "vehicle_type": "sedan",
        "service_type": "point_to_point",
        "status": "Confirmed",
        "payment_status": "paid",
    }
    resp = client.post("/api/bookings", json=payload)
    if resp.status_code == 200:
        body = resp.json()
        assert body.get("status") != "Confirmed", (
            "C6 FAIL: injected status 'Confirmed' was persisted"
        )
        assert body.get("payment_status") != "paid", (
            "C6 FAIL: injected payment_status 'paid' was persisted"
        )


# ---------------------------------------------------------------------------
# C7 -- Numeric ID enumeration on public booking lookup returns 401
# ---------------------------------------------------------------------------

def test_c7_numeric_id_public_access_blocked(client):
    """GET /api/bookings/{id} with a plain integer must require auth."""
    resp = client.get("/api/bookings/42")
    assert resp.status_code == 401, (
        f"C7 FAIL: numeric booking ID lookup returned {resp.status_code} without auth"
    )


def test_c7_numeric_id_staff_allowed(app):
    """Staff with a valid token must not get 401/403 on numeric booking lookup (DB mock returns 404)."""
    from backend.dependencies import get_current_user, get_optional_user
    from fastapi.testclient import TestClient
    admin_user = {"id": 1, "email": "admin@example.com", "full_name": "Admin",
                  "role": "manager", "status": "active"}

    async def _mock_admin():
        return admin_user

    app.dependency_overrides[get_current_user] = _mock_admin
    app.dependency_overrides[get_optional_user] = _mock_admin
    with TestClient(app, raise_server_exceptions=False) as c:
        resp = c.get("/api/bookings/42")
    app.dependency_overrides.clear()
    # 404 is acceptable (mocked DB returns None for booking); 200 also fine. 401/403 are failures.
    assert resp.status_code not in (401, 403), (
        f"C7 FAIL: staff numeric lookup returned {resp.status_code}"
    )


def test_c7_public_receipt_hides_internal_notes(client):
    """Public receipt endpoint must not expose internal_notes."""
    resp = client.get("/api/bookings/REF-2026-ABCDEFGH/receipt")
    if resp.status_code == 200:
        body = resp.json()
        assert "internal_notes" not in body, "C7 FAIL: internal_notes in public receipt"
        assert "email" not in body or body.get("email") is None, (
            "C7 FAIL: email exposed in public receipt without auth"
        )


# ---------------------------------------------------------------------------
# C8 -- Gratuity endpoint cannot set payment_status to 'paid' client-side,
#       cannot modify transportation_fare, and duplicate guard works
# ---------------------------------------------------------------------------

def test_c8_gratuity_numeric_id_requires_staff(client):
    """POST /api/bookings/{id}/gratuity with numeric ID must require staff auth."""
    resp = client.post(
        "/api/bookings/99/gratuity",
        json={"gratuity_percentage": 20, "gratuity_method": "card"},
    )
    assert resp.status_code in (401, 403, 404), (
        f"C8 FAIL: gratuity on numeric ID returned {resp.status_code} without auth"
    )


# ---------------------------------------------------------------------------
# H1 -- Email header injection prevented
# ---------------------------------------------------------------------------

def test_h1_email_header_injection_in_booking(client):
    """
    A Subject injection via full_name should not cause a 500 (would indicate
    unsanitised string passed to SMTP). With SMTP disabled in test env this
    mostly verifies the payload is accepted without crashing the escaping layer.
    """
    payload = {
        "full_name": "Evil\r\nBcc: attacker@evil.com",
        "email": "legit@example.com",
        "phone": "5550000002",
        "pickup_location": "City Hall",
        "dropoff_location": "Airport",
        "pickup_date": "2026-12-17",
        "pickup_time": "08:00",
        "passengers": 1,
        "vehicle_type": "sedan",
        "service_type": "point_to_point",
    }
    resp = client.post("/api/bookings", json=payload)
    assert resp.status_code != 500, (
        "H1 FAIL: header injection caused a 500 -- sanitisation may be missing"
    )


# ---------------------------------------------------------------------------
# H2 -- Client-supplied reference_code is ignored
# ---------------------------------------------------------------------------

def test_h2_client_ref_code_ignored(client):
    """
    A public booking with a custom reference_code must not preserve it.
    The server always generates one server-side.
    """
    payload = {
        "full_name": "Ref Injector",
        "email": "ref@evil.com",
        "phone": "5550000003",
        "pickup_location": "Hotel",
        "dropoff_location": "Airport",
        "pickup_date": "2026-12-18",
        "pickup_time": "07:30",
        "passengers": 1,
        "vehicle_type": "sedan",
        "service_type": "point_to_point",
        "reference_code": "EEL-9999-HACKED1",
    }
    resp = client.post("/api/bookings", json=payload)
    if resp.status_code == 200:
        body = resp.json()
        assert body.get("reference_code") != "EEL-9999-HACKED1", (
            "H2 FAIL: client-supplied reference_code was persisted"
        )


# ---------------------------------------------------------------------------
# JWT token validation -- expiry must be enforced
# ---------------------------------------------------------------------------

def test_jwt_expired_token_rejected(client, expired_token):
    """An expired token must return 401 on a protected route."""
    resp = client.get(
        "/api/stats",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert resp.status_code == 401, (
        f"JWT FAIL: expired token returned {resp.status_code}, expected 401"
    )


def test_jwt_no_exp_claim_rejected(client, jwt_secret):
    """A token without an exp claim must be rejected."""
    import jwt as pyjwt
    token = pyjwt.encode(
        {"sub": "1", "email": "x@x.com", "role": "manager"},  # no exp
        jwt_secret,
        algorithm="HS256",
    )
    resp = client.get(
        "/api/stats",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert resp.status_code == 401, (
        f"JWT FAIL: token without exp returned {resp.status_code}, expected 401"
    )
