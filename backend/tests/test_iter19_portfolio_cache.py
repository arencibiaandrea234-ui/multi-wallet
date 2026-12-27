# Iter19 regression: portfolio shape + portfolio cache invalidation on single-wallet create/delete (bitcoin account)
import os, time, secrets
import pytest
import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"


@pytest.fixture(scope="module")
def H():
    r = requests.post(f"{BASE}/auth/login", json={"username": "bitcoin", "password": "Ads102030@@"})
    if r.status_code != 200:
        pytest.skip("login failed")
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_portfolio_shape(H):
    t = time.time()
    r = requests.get(f"{BASE}/portfolio", headers=H)
    print(f"portfolio {(time.time()-t)*1000:.0f}ms")
    assert r.status_code == 200
    d = r.json()
    assert isinstance(d["total_wallets"], int)
    assert "total_usd" in d


def test_create_reflects_immediately_then_delete(H):
    before = requests.get(f"{BASE}/portfolio", headers=H).json()["total_wallets"]
    addr = "0x" + secrets.token_hex(20)
    r = requests.post(f"{BASE}/wallets", headers=H, json={"address": addr, "label": "TEST_iter19_manual", "networks": [n["id"] for n in requests.get(f"{BASE}/networks", headers=H).json() if n["type"] == "evm"][:2]})
    assert r.status_code in (200, 201), r.text
    w = r.json()
    wid = w["id"]
    try:
        assert w["address"].lower() == addr.lower()
        after = requests.get(f"{BASE}/portfolio", headers=H).json()["total_wallets"]
        assert after == before + 1
        p = requests.patch(f"{BASE}/wallets/{wid}", headers=H, json={"label": "TEST_iter19_renamed"})
        assert p.status_code == 200, p.text
        assert p.json()["label"] == "TEST_iter19_renamed"
    finally:
        d = requests.delete(f"{BASE}/wallets/{wid}", headers=H)
        assert d.status_code in (200, 204)
    final = requests.get(f"{BASE}/portfolio", headers=H).json()["total_wallets"]
    assert final == before
