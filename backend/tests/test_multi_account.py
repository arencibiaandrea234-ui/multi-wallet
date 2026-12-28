# Multi-account (admin "full" scope vs secondary "bitcoin" btc_eth scope) isolation tests.
# Admin creds from env APP_LOGIN_USER/APP_LOGIN_PASSWORD; secondary creds from env BTC_TEST_USER/BTC_TEST_PASSWORD.
# Never calls DELETE /api/wallets as admin.
import os
import secrets
import base58
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADMIN_USER, ADMIN_PWD = os.environ.get("APP_LOGIN_USER"), os.environ.get("APP_LOGIN_PASSWORD")
BTC_USER, BTC_PWD = os.environ.get("BTC_TEST_USER"), os.environ.get("BTC_TEST_PASSWORD")
SETTINGS_PWD = os.environ.get("BTC_SETTINGS_PASSWORD")


def evm_addr():
    return "0x" + secrets.token_hex(20)


def btc_addr():
    return base58.b58encode_check(b"\x00" + secrets.token_bytes(20)).decode()


def tron_addr():
    return base58.b58encode_check(b"\x41" + secrets.token_bytes(20)).decode()


def sol_addr():
    b = b"\x01" + secrets.token_bytes(31)
    return base58.b58encode(b).decode()


def H(tok, extra=None):
    h = {"Authorization": f"Bearer {tok}"}
    if extra:
        h.update(extra)
    return h


def _login(u, p):
    return requests.post(f"{BASE_URL}/api/auth/login", json={"username": u, "password": p}, timeout=30)


@pytest.fixture(scope="module")
def admin_tok():
    if not ADMIN_USER:
        pytest.skip("no admin creds")
    r = _login(ADMIN_USER, ADMIN_PWD)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def btc_tok():
    if not BTC_USER:
        pytest.skip("no btc creds")
    r = _login(BTC_USER, BTC_PWD)
    assert r.status_code == 200, r.text
    return r.json()["token"]


@pytest.fixture(scope="module")
def created():
    ids = {"admin": [], "btc": []}
    yield ids
    a = _login(ADMIN_USER, ADMIN_PWD).json()["token"]
    b = _login(BTC_USER, BTC_PWD).json()["token"]
    for wid in ids["admin"]:
        requests.delete(f"{BASE_URL}/api/wallets/{wid}", headers=H(a), timeout=30)
    for wid in ids["btc"]:
        requests.delete(f"{BASE_URL}/api/wallets/{wid}", headers=H(b), timeout=30)


def all_wallets(tok):
    out, skip = [], 0
    while True:
        r = requests.get(f"{BASE_URL}/api/wallets", params={"skip": skip, "limit": 500}, headers=H(tok), timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        out += d["items"]
        skip += 500
        if skip >= d["total"]:
            return out, d["total"]


# Auth
def test_btc_login_and_wrong_password():
    r = _login(BTC_USER, BTC_PWD)
    assert r.status_code == 200 and isinstance(r.json()["token"], str)
    r2 = _login(BTC_USER, "wrong-pass-xyz")
    assert r2.status_code == 401


def test_me_scopes(admin_tok, btc_tok):
    b = requests.get(f"{BASE_URL}/api/auth/me", headers=H(btc_tok), timeout=30).json()
    a = requests.get(f"{BASE_URL}/api/auth/me", headers=H(admin_tok), timeout=30).json()
    assert sorted(b["enabled_networks"]) == ["bitcoin-mainnet", "eth-mainnet"] and b["username"] == "bitcoin"
    assert len(a["enabled_networks"]) == 10


# Networks by scope
def test_networks(admin_tok, btc_tok):
    b = requests.get(f"{BASE_URL}/api/networks", headers=H(btc_tok), timeout=30).json()
    assert sorted(n["id"] for n in b) == ["bitcoin-mainnet", "eth-mainnet"]
    a = requests.get(f"{BASE_URL}/api/networks", headers=H(admin_tok), timeout=30).json()
    assert len(a) == 10


# Admin regression
def test_admin_wallets_non_empty(admin_tok):
    r = requests.get(f"{BASE_URL}/api/wallets", headers=H(admin_tok), timeout=30)
    assert r.status_code == 200 and r.json()["total"] > 0


# Manual add + isolation
def test_manual_add_isolation(admin_tok, btc_tok, created):
    addr_b = evm_addr()
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_btc_eth", "address": addr_b, "networks": ["eth-mainnet"]}, headers=H(btc_tok), timeout=30)
    assert r.status_code == 201, r.text
    wid_b = r.json()["id"]
    created["btc"].append(wid_b)
    assert r.json()["networks"] == ["eth-mainnet"]

    addr_a = evm_addr()
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_admin", "address": addr_a, "networks": ["eth-mainnet", "base-mainnet"]}, headers=H(admin_tok), timeout=30)
    assert r.status_code == 201, r.text
    wid_a = r.json()["id"]
    created["admin"].append(wid_a)

    b_items, _ = all_wallets(btc_tok)
    assert wid_b in [w["id"] for w in b_items]
    assert wid_a not in [w["id"] for w in b_items]
    a_items, _ = all_wallets(admin_tok)
    assert wid_b not in [w["id"] for w in a_items]
    # direct access cross-account
    assert requests.get(f"{BASE_URL}/api/wallets/{wid_a}", headers=H(btc_tok), timeout=30).status_code == 404
    assert requests.get(f"{BASE_URL}/api/wallets/{wid_b}", headers=H(admin_tok), timeout=30).status_code == 404
    assert requests.delete(f"{BASE_URL}/api/wallets/{wid_a}", headers=H(btc_tok), timeout=30).status_code == 404
    assert requests.patch(f"{BASE_URL}/api/wallets/{wid_a}", json={"label": "hack"}, headers=H(btc_tok), timeout=30).status_code == 404


def test_manual_add_disallowed_network(btc_tok):
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_x", "address": evm_addr(), "networks": ["base-mainnet"]}, headers=H(btc_tok), timeout=30)
    assert r.status_code in (403, 422), r.text


def test_manual_add_tron_solana_rejected(btc_tok):
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_t", "address": tron_addr(), "networks": ["tron-mainnet"]}, headers=H(btc_tok), timeout=30)
    assert r.status_code in (403, 422), r.text
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_s", "address": sol_addr(), "networks": ["solana-mainnet"]}, headers=H(btc_tok), timeout=30)
    assert r.status_code in (403, 422), r.text


def test_patch_networks_scope(btc_tok, created):
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_p", "address": evm_addr(), "networks": ["eth-mainnet"]}, headers=H(btc_tok), timeout=30)
    wid = r.json()["id"]
    created["btc"].append(wid)
    r = requests.patch(f"{BASE_URL}/api/wallets/{wid}", json={"networks": ["eth-mainnet", "polygon-mainnet"]}, headers=H(btc_tok), timeout=30)
    assert r.status_code in (403, 422), r.text


def test_manual_add_btc(btc_tok, created):
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_btc", "address": btc_addr(), "networks": ["bitcoin-mainnet"]}, headers=H(btc_tok), timeout=30)
    assert r.status_code == 201, r.text
    created["btc"].append(r.json()["id"])


# Alchemy key isolation (no key for bitcoin)
def test_bulk_import_503_without_key(btc_tok):
    items = [{"address": evm_addr(), "derivation_index": 0, "chain_type": "evm"},
             {"address": btc_addr(), "derivation_index": 0, "chain_type": "bitcoin"}]
    r = requests.post(f"{BASE_URL}/api/wallets/bulk-import", json={"addresses": items}, headers=H(btc_tok), timeout=30)
    assert r.status_code == 503, r.text
    assert "Alchemy" in r.json()["detail"]
    b_items, _ = all_wallets(btc_tok)
    assert items[0]["address"] not in [w["address"] for w in b_items]


def test_assets_and_rescan_503(btc_tok, created):
    wid = created["btc"][0]
    r = requests.get(f"{BASE_URL}/api/wallets/{wid}/assets", headers=H(btc_tok), timeout=30)
    assert r.status_code == 503 and "Alchemy" in r.json()["detail"], r.text
    r = requests.post(f"{BASE_URL}/api/wallets/rescan", headers=H(btc_tok), timeout=30)
    assert r.status_code == 503 and "Alchemy" in r.json()["detail"], r.text


def test_bulk_import_tron_solana_dropped(btc_tok):
    t, s = tron_addr(), sol_addr()
    items = [{"address": t, "derivation_index": 0, "chain_type": "tron"},
             {"address": s, "derivation_index": 0, "chain_type": "solana"}]
    r = requests.post(f"{BASE_URL}/api/wallets/bulk-import", json={"addresses": items}, headers=H(btc_tok), timeout=30)
    assert r.status_code == 422, r.text  # nothing valid
    b_items, _ = all_wallets(btc_tok)
    addrs = [w["address"] for w in b_items]
    assert t not in addrs and s not in addrs


# Cross-account address collision (same address in both accounts)
def test_same_address_both_accounts(admin_tok, btc_tok, created):
    addr = evm_addr()
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_shared", "address": addr, "networks": ["eth-mainnet"]}, headers=H(admin_tok), timeout=30)
    assert r.status_code == 201
    created["admin"].append(r.json()["id"])
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_shared", "address": addr, "networks": ["eth-mainnet"]}, headers=H(btc_tok), timeout=30)
    if r.status_code == 201:
        created["btc"].append(r.json()["id"])
    assert r.status_code == 201, f"bitcoin account cannot add an address the admin owns: {r.status_code} {r.text}"


# Clear-all isolation (only as bitcoin)
def test_clear_isolation(admin_tok, btc_tok, created):
    _, admin_before = all_wallets(admin_tok)
    r = requests.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_clear", "address": evm_addr(), "networks": ["eth-mainnet"]}, headers=H(btc_tok), timeout=30)
    assert r.status_code == 201
    r = requests.delete(f"{BASE_URL}/api/wallets", headers=H(btc_tok), timeout=30)
    assert r.status_code == 200 and r.json()["deleted"] >= 1
    _, b_after = all_wallets(btc_tok)
    assert b_after == 0
    _, admin_after = all_wallets(admin_tok)
    assert admin_after == admin_before
    created["btc"].clear()


# Settings / Alchemy key validation path for bitcoin
def test_settings_alchemy_key_flow(admin_tok, btc_tok):
    st = requests.get(f"{BASE_URL}/api/settings/status", headers=H(btc_tok), timeout=30).json()
    if not st["password_set"]:
        r = requests.post(f"{BASE_URL}/api/settings/password", json={"password": SETTINGS_PWD}, headers=H(btc_tok), timeout=30)
        assert r.status_code == 201, r.text
    r = requests.post(f"{BASE_URL}/api/settings/login", json={"password": SETTINGS_PWD}, headers=H(btc_tok), timeout=30)
    assert r.status_code == 200, r.text
    stok = r.json()["token"]
    r = requests.get(f"{BASE_URL}/api/settings/alchemy-key", headers=H(btc_tok, {"X-Settings-Token": stok}), timeout=30)
    assert r.status_code == 200 and r.json()["configured"] is False, r.text
    r = requests.put(f"{BASE_URL}/api/settings/alchemy-key", json={"api_key": "TEST_invalid_key_123456"}, headers=H(btc_tok, {"X-Settings-Token": stok}), timeout=30)
    assert r.status_code == 422, r.text
    # bitcoin's settings token must not work for admin settings
    r = requests.get(f"{BASE_URL}/api/settings/alchemy-key", headers=H(admin_tok, {"X-Settings-Token": stok}), timeout=30)
    assert r.status_code == 401
    # still no key afterwards
    r = requests.get(f"{BASE_URL}/api/settings/alchemy-key", headers=H(btc_tok, {"X-Settings-Token": stok}), timeout=30)
    assert r.json()["configured"] is False
