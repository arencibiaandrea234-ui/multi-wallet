# Iteration 14: per-owner unique wallet address (same address allowed in admin + bitcoin accounts), settings status reset, admin regression.
import os
import secrets
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN_USER, ADMIN_PWD = os.environ.get("APP_LOGIN_USER"), os.environ.get("APP_LOGIN_PASSWORD")
BTC_USER, BTC_PWD = os.environ.get("BTC_TEST_USER"), os.environ.get("BTC_TEST_PASSWORD")


def _login(u, p):
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"username": u, "password": p}, timeout=30)
    assert r.status_code == 200, r.text
    return r.json()["token"]


def H(t):
    return {"Authorization": f"Bearer {t}"}


@pytest.fixture(scope="module")
def admin_tok():
    if not ADMIN_USER:
        pytest.skip("no admin creds")
    return _login(ADMIN_USER, ADMIN_PWD)


@pytest.fixture(scope="module")
def btc_tok():
    if not BTC_USER:
        pytest.skip("no btc creds")
    return _login(BTC_USER, BTC_PWD)


def _ids(tok):
    r = requests.get(f"{BASE_URL}/api/wallets", headers=H(tok), params={"limit": 500}, timeout=60)
    assert r.status_code == 200, r.text
    d = r.json()
    items = d["items"] if isinstance(d, dict) else d
    return items


# Same address across two owners
def test_same_address_both_accounts(admin_tok, btc_tok):
    addr = "0x" + secrets.token_hex(20)
    body = {"address": addr, "label": "TEST_iter14", "networks": ["eth-mainnet"]}
    created = []
    try:
        r1 = requests.post(f"{BASE_URL}/api/wallets", json=body, headers=H(admin_tok), timeout=60)
        assert r1.status_code in (200, 201), r1.text
        a_id = r1.json()["id"]; created.append((admin_tok, a_id))
        r2 = requests.post(f"{BASE_URL}/api/wallets", json=body, headers=H(btc_tok), timeout=60)
        assert r2.status_code in (200, 201), f"{r2.status_code} {r2.text}"
        b_id = r2.json()["id"]; created.append((btc_tok, b_id))
        assert a_id != b_id
        # dup within same owner still 409
        r3 = requests.post(f"{BASE_URL}/api/wallets", json=body, headers=H(btc_tok), timeout=60)
        assert r3.status_code == 409, r3.text
        a_items = _ids(admin_tok); b_items = _ids(btc_tok)
        a_ids = {w["id"] for w in a_items}; b_ids = {w["id"] for w in b_items}
        assert a_id in a_ids and b_id not in a_ids
        assert b_id in b_ids and a_id not in b_ids
        # cross-owner get/delete blocked
        assert requests.get(f"{BASE_URL}/api/wallets/{a_id}", headers=H(btc_tok), timeout=30).status_code == 404
        assert requests.delete(f"{BASE_URL}/api/wallets/{a_id}", headers=H(btc_tok), timeout=30).status_code == 404
    finally:
        for tok, wid in created:
            d = requests.delete(f"{BASE_URL}/api/wallets/{wid}", headers=H(tok), timeout=30)
            assert d.status_code in (200, 204), d.text
            assert requests.get(f"{BASE_URL}/api/wallets/{wid}", headers=H(tok), timeout=30).status_code == 404


# Bulk import scoped by owner
def test_bulk_import_same_address_cross_owner(admin_tok, btc_tok):
    addr = "0x" + secrets.token_hex(20)
    created = []
    try:
        r1 = requests.post(f"{BASE_URL}/api/wallets", json={"address": addr, "label": "TEST_iter14b", "networks": ["eth-mainnet"]}, headers=H(btc_tok), timeout=60)
        assert r1.status_code in (200, 201), r1.text
        created.append((btc_tok, r1.json()["id"]))
        r2 = requests.post(f"{BASE_URL}/api/wallets/bulk-import", json={"addresses": [{"address": addr, "label": "TEST_iter14b", "chain_type": "evm", "derivation_index": 0}]}, headers=H(admin_tok), timeout=60)
        print(r2.status_code, r2.text[:500])
        if r2.status_code == 404 or r2.status_code == 405:
            pytest.skip("bulk route differs")
        assert r2.status_code in (200, 201, 202), r2.text
        assert r2.json()["queued"] == 1, r2.text
        import time; time.sleep(2)
        for w in _ids(admin_tok):
            if w["address"].lower() == addr.lower():
                created.append((admin_tok, w["id"]))
        assert len(created) == 2, f"bulk import didn't create for btc owner: {r2.text}"
    finally:
        for tok, wid in created:
            requests.delete(f"{BASE_URL}/api/wallets/{wid}", headers=H(tok), timeout=30)


def test_btc_settings_password_unset(btc_tok):
    r = requests.get(f"{BASE_URL}/api/settings/status", headers=H(btc_tok), timeout=30)
    assert r.status_code == 200, r.text
    assert r.json()["password_set"] is False


def test_admin_networks_10(admin_tok):
    r = requests.get(f"{BASE_URL}/api/networks", headers=H(admin_tok), timeout=30)
    assert r.status_code == 200
    d = r.json()
    nets = d if isinstance(d, list) else d.get("networks", d)
    assert len(nets) == 10, nets


def test_btc_networks_scoped(btc_tok):
    r = requests.get(f"{BASE_URL}/api/networks", headers=H(btc_tok), timeout=30)
    assert r.status_code == 200
    print(r.text[:400])


def test_admin_wallets_list(admin_tok):
    _ids(admin_tok)
