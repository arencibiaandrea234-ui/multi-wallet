# App global login (require_app_login middleware, /api/auth/*) regression tests.
# Credentials come from env APP_TEST_USER / APP_TEST_PASSWORD (never stored in repo).
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
USER = os.environ.get("APP_TEST_USER")
PWD = os.environ.get("APP_TEST_PASSWORD")

PROTECTED = ["/api/wallets", "/api/portfolio", "/api/wallets/export.csv", "/api/settings/status", "/api/networks", "/api/auth/me"]


def _login(user=USER, pwd=PWD):
    return requests.post(f"{BASE_URL}/api/auth/login", json={"username": user, "password": pwd}, timeout=30)


@pytest.fixture(scope="module")
def token():
    if not USER or not PWD:
        pytest.skip("APP_TEST_USER/APP_TEST_PASSWORD not set")
    r = _login()
    assert r.status_code == 200, r.text
    t = r.json()["token"]
    yield t
    requests.post(f"{BASE_URL}/api/auth/logout", headers={"Authorization": f"Bearer {t}"}, timeout=30)


# Public root
def test_root_public():
    r = requests.get(f"{BASE_URL}/api/", timeout=30)
    assert r.status_code == 200


# Protected without token / invalid token
@pytest.mark.parametrize("path", PROTECTED)
def test_protected_no_token(path):
    r = requests.get(f"{BASE_URL}{path}", timeout=30)
    assert r.status_code == 401
    assert r.json()["detail"] == "Faça login para continuar."


@pytest.mark.parametrize("path", PROTECTED)
def test_protected_invalid_token(path):
    r = requests.get(f"{BASE_URL}{path}", headers={"Authorization": "Bearer invalid123"}, timeout=30)
    assert r.status_code == 401


def test_write_routes_no_token():
    assert requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_x", "address": "0x" + "1" * 40}, timeout=30).status_code == 401
    assert requests.delete(f"{BASE_URL}/api/wallets/nonexistent", timeout=30).status_code == 401
    assert requests.post(f"{BASE_URL}/api/settings/login", json={"password": "x"}, timeout=30).status_code == 401


# Wrong login (only 2, then correct login resets counter in fixture usage)
def test_wrong_login_then_correct():
    r = _login(USER or "x", "wrong-pass")
    assert r.status_code == 401
    assert r.json()["detail"] == "Usuário ou senha incorretos."
    r = _login("someoneelse", PWD or "x")
    assert r.status_code == 401
    r = _login((USER or "").upper())  # case-insensitive username
    assert r.status_code == 200
    t = r.json()["token"]
    assert isinstance(t, str) and len(t) > 20
    requests.post(f"{BASE_URL}/api/auth/logout", headers={"Authorization": f"Bearer {t}"}, timeout=30)


def test_login_validation():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"username": "", "password": ""}, timeout=30)
    assert r.status_code == 422


# With token routes return 200
@pytest.mark.parametrize("path", PROTECTED)
def test_protected_with_token(token, path):
    r = requests.get(f"{BASE_URL}{path}", headers={"Authorization": f"Bearer {token}"}, timeout=60)
    assert r.status_code == 200, r.text
    if path == "/api/wallets/export.csv":
        assert "text/csv" in r.headers.get("content-type", "")


# Logout invalidates token
def test_logout_invalidates():
    r = _login()
    assert r.status_code == 200
    t = r.json()["token"]
    h = {"Authorization": f"Bearer {t}"}
    assert requests.get(f"{BASE_URL}/api/auth/me", headers=h, timeout=30).status_code == 200
    assert requests.post(f"{BASE_URL}/api/auth/logout", headers=h, timeout=30).status_code == 200
    assert requests.get(f"{BASE_URL}/api/auth/me", headers=h, timeout=30).status_code == 401
    assert requests.get(f"{BASE_URL}/api/wallets", headers=h, timeout=30).status_code == 401


# Wallet CRUD still works behind auth (create -> get -> delete by id)
def test_wallet_crud_with_token(token):
    h = {"Authorization": f"Bearer {token}"}
    addr = "0x000000000000000000000000000000000000dEaD"
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_auth_wallet", "address": addr, "networks": ["eth-mainnet"]}, headers=h, timeout=60)
    assert r.status_code in (201, 409), r.text
    if r.status_code == 201:
        wid = r.json()["id"]
        g = requests.get(f"{BASE_URL}/api/wallets/{wid}", headers=h, timeout=30)
        assert g.status_code == 200 and g.json()["label"] == "TEST_auth_wallet"
        d = requests.delete(f"{BASE_URL}/api/wallets/{wid}", headers=h, timeout=30)
        assert d.status_code == 204
        assert requests.get(f"{BASE_URL}/api/wallets/{wid}", headers=h, timeout=30).status_code == 404
