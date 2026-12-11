"""Unit tests for customer authentication helpers (no database)."""
import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from backend.config import settings
from backend.utils import customer_auth as ca


def test_argon2id_hash_and_verify():
    h = ca.hash_password("a long and private passphrase")
    assert h.startswith("$argon2id$")
    assert ca.verify_password("a long and private passphrase", h)
    assert not ca.verify_password("a long and private passphrasE", h)


def test_verify_without_hash_is_false_but_still_does_work():
    assert ca.verify_password("anything at all here", None) is False
    assert ca.verify_password("x", "not-a-hash") is False


@pytest.mark.parametrize("pw,ok", [
    ("short", False),
    ("x" * 129, False),
    ("passwordpassword", False),
    ("aaaaaaaaaaaaaaaa", False),
    ("johnsmith likes long trips", False),  # contains the email name
    ("correct horse battery staple", True),
    ("Ünïcödé pässphrase wörks", True),
])
def test_password_policy(pw, ok):
    assert (ca.password_policy_error(pw, "johnsmith@example.com") is None) is ok


def test_token_hash_is_bound_to_customer_and_purpose():
    a = ca.token_hash(1, "verify_email", "123456")
    assert a != ca.token_hash(2, "verify_email", "123456")
    assert a != ca.token_hash(1, "reset_password", "123456")
    assert a == ca.token_hash(1, "verify_email", "123456")


def test_numeric_code_shape():
    codes = {ca.new_numeric_code() for _ in range(50)}
    assert all(len(c) == 6 and c.isdigit() for c in codes)
    assert len(codes) > 40


def test_cookie_name_uses_host_prefix_in_production():
    with patch.object(type(settings), "is_production", property(lambda self: True)):
        assert ca.cookie_name() == "__Host-everest_session"
    with patch.object(type(settings), "is_production", property(lambda self: False)):
        assert ca.cookie_name() == "everest_session"


def _req(method="POST", headers=None):
    return SimpleNamespace(method=method, headers={k.lower(): v for k, v in (headers or {}).items()})


def test_csrf_rules():
    run = asyncio.run
    run(ca.csrf_protect(_req("GET")))  # safe methods pass
    with pytest.raises(HTTPException):
        run(ca.csrf_protect(_req("POST")))
    with pytest.raises(HTTPException):
        run(ca.csrf_protect(_req("POST", {"X-Requested-With": "XMLHttpRequest", "Origin": "https://evil.example"})))
    origin = settings.allowed_origins[0]
    run(ca.csrf_protect(_req("POST", {"X-Requested-With": "XMLHttpRequest", "Origin": origin})))


class _Resp:
    def __init__(self, text, code=200):
        self.text, self.status_code = text, code


class _Client:
    def __init__(self, resp):
        self.resp = resp

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, headers=None):
        assert url.endswith("/range/" + url[-5:]) and len(url.split("/")[-1]) == 5  # only a 5-char prefix leaves
        return self.resp


def test_breach_check_matches_suffix_and_fails_open():
    import hashlib
    pw = "correct horse battery staple"
    digest = hashlib.sha1(pw.encode()).hexdigest().upper()
    with patch.object(settings, "CHECK_BREACHED_PASSWORDS", True):
        with patch.object(ca.httpx, "AsyncClient", lambda timeout: _Client(_Resp(f"{digest[5:]}:12\r\nABC:1"))):
            assert asyncio.run(ca.is_breached_password(pw)) is True
        with patch.object(ca.httpx, "AsyncClient", lambda timeout: _Client(_Resp("ABC:1"))):
            assert asyncio.run(ca.is_breached_password(pw)) is False
        with patch.object(ca.httpx, "AsyncClient", lambda timeout: _Client(_Resp("", 503))):
            assert asyncio.run(ca.is_breached_password(pw)) is False
