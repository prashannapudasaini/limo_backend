#!/usr/bin/env bash
# Read-only smoke test for a running Everest Executive Limo API.
# Usage: deploy/smoke_test.sh https://api.rideeverest.com
# Creates nothing and changes nothing: it only checks that the service is up and that
# sign-in protection, CSRF protection and booking/payment access rules are switched on.
set -uo pipefail
BASE="${1:?usage: smoke_test.sh BASE_URL}"
BASE="${BASE%/}"
fail=0

check() {  # name expected_code method path [extra curl args...]
  local name="$1" want="$2" method="$3" path="$4"; shift 4
  local got
  got=$(curl -s -o /dev/null -w '%{http_code}' -X "$method" --max-time 15 "$@" "$BASE$path")
  if [ "$got" = "$want" ]; then echo "ok    $name ($got)"; else echo "FAIL  $name: expected $want, got $got"; fail=1; fi
}

XHR=(-H 'X-Requested-With: XMLHttpRequest' -H 'Content-Type: application/json')

check "health"                                  200 GET  /health
check "public fleet API"                        200 GET  /api/fleet
check "account needs a session"                 401 GET  /api/customer/me
check "logout without CSRF header is blocked"   403 POST /api/customer/logout
check "foreign Origin is blocked"               403 POST /api/customer/logout "${XHR[@]}" -H 'Origin: https://evil.example'
check "booking needs sign-in"                   401 POST /api/bookings "${XHR[@]}" --data '{"pickup_location":"a","dropoff_location":"b","pickup_date":"2030-01-01","pickup_time":"10:00","full_name":"Smoke","email":"smoke@example.com","phone":"1"}'
check "receipt needs sign-in"                   401 GET  /api/bookings/EEL-2000-SMOKETST/receipt
check "Zelle details need sign-in"              401 GET  /api/payments/zelle/EEL-2000-SMOKETST
check "Zelle review is staff-only"              401 POST /api/payments/zelle/EEL-2000-SMOKETST/review "${XHR[@]}" --data '{"received":true}'
check "card checkout needs sign-in"             401 POST /api/payments/create-checkout-session "${XHR[@]}" --data '{"reference_code":"EEL-2000-SMOKETST"}'
check "admin API needs a token"                 401 GET  /api/admin/overview
check "bad login is rejected"                   401 POST /api/customer/login "${XHR[@]}" --data '{"email":"no-such-user@example.com","password":"definitely wrong pw"}'

if [ "$fail" -ne 0 ]; then echo "Smoke test FAILED"; exit 1; fi
echo "Smoke test passed"
