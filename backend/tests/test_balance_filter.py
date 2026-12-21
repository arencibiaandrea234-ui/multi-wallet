# Iteration 4: GET /api/wallets?balance=all|funded|zero filter + pagination
import os
import time
import secrets
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
VITALIK = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"
T = 120


@pytest.fixture(scope="module")
def s():
    return requests.Session()


@pytest.fixture(scope="module")
def data(s):
    ids = []
    rnd = ["0x" + secrets.token_hex(20) for _ in range(5)]
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": [
        {"address": a, "derivation_index": i, "label": f"TEST_F{i}"} for i, a in enumerate(rnd)]}, timeout=T)
    assert r.status_code == 202, r.text
    r = s.post(f"{API}/wallets", json={"address": VITALIK, "label": "TEST_Vitalik", "networks": ["eth-mainnet"]}, timeout=T)
    vit_id = r.json().get("id") if r.status_code in (200, 201) else None
    # wait for balance checks
    for _ in range(60):
        ws = s.get(f"{API}/wallets", params={"limit": 500}, timeout=T).json()["items"]
        mine = [w for w in ws if w["label"].startswith("TEST_")]
        if len(mine) >= 5 and all(w["balance_checked_at"] for w in mine):
            break
        time.sleep(3)
    ws = s.get(f"{API}/wallets", params={"limit": 500}, timeout=T).json()["items"]
    ids = [w["id"] for w in ws if w["label"].startswith("TEST_") and (w["address"].lower() in [a.lower() for a in rnd + [VITALIK]])]
    yield {"rnd": rnd, "vit_id": vit_id}
    for i in ids:
        s.delete(f"{API}/wallets/{i}", timeout=T)


def _get(s, **p):
    r = s.get(f"{API}/wallets", params=p, timeout=T)
    assert r.status_code == 200, r.text
    return r.json()


def test_all_equals_omitted(s, data):
    a, b = _get(s, limit=500), _get(s, limit=500, balance="all")
    assert a["total"] == b["total"] >= 5
    assert [w["id"] for w in a["items"]] == [w["id"] for w in b["items"]]


def test_funded_only_positive(s, data):
    f = _get(s, limit=500, balance="funded")
    assert all(w["balance_usd"] > 0 for w in f["items"])
    assert f["total"] == len(f["items"])


def test_zero_only_nonpositive(s, data):
    z = _get(s, limit=500, balance="zero")
    assert all(w["balance_usd"] <= 0 for w in z["items"])
    addrs = {w["address"].lower() for w in z["items"]}
    assert all(a.lower() in addrs for a in data["rnd"])


def test_partition_totals(s, data):
    a, f, z = _get(s, limit=1), _get(s, limit=1, balance="funded"), _get(s, limit=1, balance="zero")
    assert a["total"] == f["total"] + z["total"]


def test_vitalik_funded(s, data):
    f = _get(s, limit=500, balance="funded")
    v = [w for w in f["items"] if w["address"].lower() == VITALIK.lower()]
    if not v:
        pytest.skip("Vitalik balance not yet resolved >0")
    assert v[0]["balance_usd"] > 0


def test_zero_pagination(s, data):
    z_all = _get(s, limit=500, balance="zero")
    p1 = _get(s, limit=2, skip=0, balance="zero")
    p2 = _get(s, limit=2, skip=2, balance="zero")
    assert p1["total"] == p2["total"] == z_all["total"]
    assert len(p1["items"]) == 2
    ids1, ids2 = {w["id"] for w in p1["items"]}, {w["id"] for w in p2["items"]}
    assert not (ids1 & ids2)
    assert [w["id"] for w in p1["items"] + p2["items"]] == [w["id"] for w in z_all["items"][:len(p1["items"]) + len(p2["items"])]]


def test_unknown_filter_value(s, data):
    r = s.get(f"{API}/wallets", params={"balance": "bogus"}, timeout=T)
    # informational: currently silently treated as 'all'
    print("bogus filter status", r.status_code)
    assert r.status_code in (200, 422)
