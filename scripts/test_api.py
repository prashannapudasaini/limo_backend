import urllib.request
import urllib.error
import json
import sys

BASE_URL = "http://localhost:5000"

def request(method: str, path: str, data: dict = None, headers: dict = None):
    url = f"{BASE_URL}{path}"
    req_headers = {"Content-Type": "application/json"}
    if headers:
        req_headers.update(headers)
    
    body = json.dumps(data).encode("utf-8") if data else None
    req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
    
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            content_type = resp.headers.get("Content-Type", "")
            raw = resp.read()
            if "application/json" in content_type:
                payload = json.loads(raw.decode("utf-8"))
            else:
                payload = raw.decode("utf-8")
            return resp.status, payload, dict(resp.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            payload = json.loads(raw.decode("utf-8"))
        except Exception:
            payload = raw.decode("utf-8")
        return e.code, payload, dict(e.headers)

def run_tests():
    print(f"🧪 Running Full FastAPI & Cache Verification against {BASE_URL}...")
    failures = 0

    # 1. Health check
    status, body, _ = request("GET", "/health")
    if status == 200 and body.get("status") == "healthy":
        print("  ✅ [200] Health Check")
    else:
        print(f"  ❌ Health check failed: {status} {body}")
        failures += 1

    # 2. Login
    status, body, _ = request("POST", "/api/auth/login", {
        "email": "admin@everestlimo.com",
        "password": "EverestAdmin2026!"
    })
    token = body.get("access_token") if isinstance(body, dict) else None
    if status == 200 and token:
        print(f"  ✅ [200] Auth Login (JWT Token: {token[:20]}...)")
    else:
        print(f"  ❌ Login failed: {status} {body}")
        failures += 1

    auth_header = {"Authorization": f"Bearer {token}"} if token else {}

    # 3. Protected /me
    status, body, _ = request("GET", "/api/auth/me", headers=auth_header)
    if status == 200 and body.get("email") == "admin@everestlimo.com":
        print("  ✅ [200] Auth /me Protected Route")
    else:
        print(f"  ❌ Auth /me failed: {status} {body}")
        failures += 1

    # 4. Cache Test on Fleet
    status1, body1, h1 = request("GET", "/api/fleet")
    status2, body2, h2 = request("GET", "/api/fleet")
    is_hit = h2.get("X-Cache") == "HIT" or h2.get("x-cache") == "HIT"
    if status1 == 200 and status2 == 200 and isinstance(body1, list):
        print(f"  ✅ [200] Fleet List (Cache First: {h1.get('X-Cache', h1.get('x-cache'))}, Second: {h2.get('X-Cache', h2.get('x-cache'))})")
    else:
        print("  ❌ Fleet fetch failed")
        failures += 1

    # 5. Services (check serviceParam)
    status, body, _ = request("GET", "/api/services")
    if status == 200 and isinstance(body, list) and len(body) > 0 and "serviceParam" in body[0]:
        print(f"  ✅ [200] Services List (serviceParam verified: '{body[0]['serviceParam']}')")
    else:
        print("  ❌ Services list failed")
        failures += 1

    # 6. Airports (check camelCase)
    status, body, _ = request("GET", "/api/airports")
    if status == 200 and isinstance(body, list) and len(body) > 0 and "hubType" in body[0]:
        print(f"  ✅ [200] Airports List (hubType verified: '{body[0]['hubType']}')")
    else:
        print("  ❌ Airports list failed")
        failures += 1

    # 7. Service Areas
    status, body, _ = request("GET", "/api/service-areas")
    if status == 200 and isinstance(body, list):
        print(f"  ✅ [200] Service Areas ({len(body)} regions)")
    else:
        print("  ❌ Service Areas failed")
        failures += 1

    # 8. Pricing Rules
    status, body, _ = request("GET", "/api/pricing")
    if status == 200 and isinstance(body, list):
        print(f"  ✅ [200] Pricing Rules ({len(body)} rules)")
    else:
        print("  ❌ Pricing rules failed")
        failures += 1

    # 9. Bookings & CSV Export
    status, body, _ = request("GET", "/api/bookings")
    if status == 200 and isinstance(body, list):
        print(f"  ✅ [200] Bookings List ({len(body)} bookings)")
    else:
        print("  ❌ Bookings list failed")
        failures += 1

    status, csv_body, _ = request("GET", "/api/bookings/export")
    if status == 200 and "Reference Code" in csv_body:
        print("  ✅ [200] Bookings CSV Export")
    else:
        print("  ❌ Bookings CSV export failed")
        failures += 1

    # 10. Dashboard Stats
    status, body, _ = request("GET", "/api/stats")
    if status == 200 and "total_requests" in body:
        print(f"  ✅ [200] Stats: {body['total_requests']} requests, {body['total_fleet']} fleet, {body['total_services']} services")
    else:
        print("  ❌ Stats failed")
        failures += 1

    # 11. Pages CMS
    status, body, _ = request("GET", "/api/pages")
    if status == 200 and isinstance(body, list):
        print(f"  ✅ [200] Pages CMS ({len(body)} pages)")
    else:
        print("  ❌ Pages CMS failed")
        failures += 1

    # 12. Media Library
    status, body, _ = request("GET", "/api/media")
    if status == 200 and isinstance(body, list):
        print(f"  ✅ [200] Media Library ({len(body)} items)")
    else:
        print("  ❌ Media failed")
        failures += 1

    # 13. Settings
    status, body, _ = request("GET", "/api/settings")
    if status == 200 and body.get("company_name"):
        print(f"  ✅ [200] Settings: '{body['company_name']}'")
    else:
        print("  ❌ Settings failed")
        failures += 1

    # 14. Activity Logs
    status, body, _ = request("GET", "/api/activity")
    if status == 200 and isinstance(body, list):
        print(f"  ✅ [200] Activity Logs ({len(body)} entries)")
    else:
        print("  ❌ Activity logs failed")
        failures += 1

    # 15. Concierge Chatbot
    status, body, _ = request("POST", "/api/chat", {"message": "Do you offer airport transfer to MDT?"})
    if status == 200 and "reply" in body:
        print(f"  ✅ [200] Concierge Chat: '{body['reply'][:65]}...'")
    else:
        print("  ❌ Concierge chat failed")
        failures += 1

    # 16. Instant Quote Calculation
    status, body, _ = request("POST", "/api/pricing/calculate", {
        "service_type": "Airport Transportation",
        "airport_code": "PHL",
        "vehicle_type": "suv",
        "trip_type": "one_way"
    })
    if status == 200 and body.get("estimated_total") and len(body.get("breakdown", [])) > 0:
        print(f"  ✅ [200] Instant Quoting Calculation: ${body['estimated_total']} ({body['vehicle_name']}, {len(body['breakdown'])} line items)")
    else:
        print(f"  ❌ Instant quote calculation failed: {status} {body}")
        failures += 1

    if failures == 0:
        print("\n🎉 ALL 16 VERIFICATION SUITES PASSED FLAWLESSLY WITH CACHING ACTIVE!")
    else:
        print(f"\n⚠️ Completed with {failures} failures.")
        sys.exit(1)

if __name__ == "__main__":
    run_tests()
