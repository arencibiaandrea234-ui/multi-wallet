# Bulk seed-phrase import (addresses only), import jobs, rescan, portfolio refactor, single wallet GET
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
T = 120
HARDHAT = [
    "0xf39Fd6e51aad88F6F4ce6aB8827279cffFb92266",
    "0x70997970C51812dc3A010C7d01b50e0d17dc79C8",
    "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC",
    "0x90F79bf6EB2c4f870365E785982E1f101E93b906",
    "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65",
    "0x9965507D1a55bcC2695C58ba16FB37d819B0A4dc",
    "0x976EA74026E726554dB657fA54763abd0C3a0aa9",
    "0x14dC79964da2C08b23698B3D3cc7Ca32193d9955",
    "0x23618e81E3f5cdF7f54C3d65f7FBc0aBf5B21E8f",
    "0xa0Ee7A142d267C1f36714E4a8F75612F20a79720",
]


@pytest.fixture(scope="module")
def s():
    return requests.Session()


def _wait_job(s, job_id, timeout=180):
    end = time.time() + timeout
    while time.time() < end:
        j = s.get(f"{API}/import-jobs/{job_id}", timeout=T).json()
        if j["status"] != "running":
            return j
        time.sleep(2)
    pytest.fail("job did not finish")


def _all_wallets(s):
    return s.get(f"{API}/wallets", params={"limit": 500}, timeout=T).json()["items"]


@pytest.fixture(scope="module", autouse=True)
def cleanup(s):
    yield
    keys = {a.lower() for a in HARDHAT}
    for w in _all_wallets(s):
        if w["address"].lower() in keys and w.get("source") == "seed_import":
            s.delete(f"{API}/wallets/{w['id']}", timeout=T)


# Invalid addresses are skipped and counted
def test_invalid_skipped(s):
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": [
        {"address": "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", "derivation_index": 0},
        {"address": HARDHAT[0], "derivation_index": 0},
    ]}, timeout=T)
    assert r.status_code == 202, r.text
    d = r.json()
    assert d["queued"] == 1 and d["invalid"] == 1 and d["duplicates"] == 0
    j = _wait_job(s, d["job_id"])
    assert j["status"] == "done" and j["processed"] == 1 and j["invalid"] == 1


# Bulk import 10 addresses, duplicates counted, balance_error must be null
def test_bulk_ten(s):
    items = [{"address": a, "derivation_index": i} for i, a in enumerate(HARDHAT)]
    items.append({"address": HARDHAT[3].lower(), "derivation_index": 3})  # in-request dup
    items.append({"address": "0x123", "derivation_index": 99})
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": items}, timeout=T)
    assert r.status_code == 202, r.text
    d = r.json()
    assert d["queued"] == 9 and d["duplicates"] == 2 and d["invalid"] == 1, d
    j = _wait_job(s, d["job_id"])
    assert j["status"] == "done" and j["processed"] == 9
    ws = {w["address"].lower(): w for w in _all_wallets(s)}
    for i, a in enumerate(HARDHAT):
        w = ws[a.lower()]
        assert w["derivation_index"] == i and w["label"] == f"Conta {i}"
        assert w["balance_checked_at"] is not None
        assert w["balance_error"] is None, w["balance_error"]
        assert len(w["networks"]) == 7


# All invalid -> 422
def test_all_invalid(s):
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": [{"address": "nope", "derivation_index": 0}]}, timeout=T)
    assert r.status_code == 422


# All duplicates -> job done immediately
def test_all_duplicates(s):
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": [{"address": HARDHAT[0], "derivation_index": 0}]}, timeout=T)
    assert r.status_code == 202
    d = r.json()
    assert d["queued"] == 0 and d["duplicates"] == 1
    assert s.get(f"{API}/import-jobs/{d['job_id']}", timeout=T).json()["status"] == "done"


# Validation limits
def test_limits(s):
    assert s.post(f"{API}/wallets/bulk-import", json={"addresses": []}, timeout=T).status_code == 422
    big = [{"address": HARDHAT[0], "derivation_index": i} for i in range(8001)]
    assert s.post(f"{API}/wallets/bulk-import", json={"addresses": big}, timeout=T).status_code == 422
    neg = [{"address": HARDHAT[0], "derivation_index": -1}]
    assert s.post(f"{API}/wallets/bulk-import", json={"addresses": neg}, timeout=T).status_code == 422
    assert s.get(f"{API}/import-jobs/does-not-exist", timeout=T).status_code == 404


# List: sorted desc, pagination, total includes zero balance
def test_list_sorted_paginated(s):
    d = s.get(f"{API}/wallets", params={"limit": 500}, timeout=T).json()
    bals = [w["balance_usd"] for w in d["items"]]
    assert bals == sorted(bals, reverse=True)
    assert d["total"] >= 10
    p1 = s.get(f"{API}/wallets", params={"skip": 0, "limit": 5}, timeout=T).json()["items"]
    p2 = s.get(f"{API}/wallets", params={"skip": 5, "limit": 5}, timeout=T).json()["items"]
    assert len(p1) == 5 and not ({w["id"] for w in p1} & {w["id"] for w in p2})
    assert "address_key" not in p1[0] and "_id" not in p1[0]


# Single wallet GET
def test_get_single(s):
    w = _all_wallets(s)[0]
    r = s.get(f"{API}/wallets/{w['id']}", timeout=T)
    assert r.status_code == 200 and r.json()["address"] == w["address"]
    assert s.get(f"{API}/wallets/nope", timeout=T).status_code == 404


# Portfolio counts
def test_portfolio(s):
    p = s.get(f"{API}/portfolio", timeout=T).json()
    ws = _all_wallets(s)
    assert p["total_wallets"] == len(ws)
    assert p["with_balance"] == sum(1 for w in ws if w["balance_usd"] > 0)
    assert len(p["wallets"]) <= 12
    assert abs(p["total_usd"] - sum(w["balance_usd"] for w in ws)) < 0.05
    for k in ("by_network", "top_holdings", "pending"):
        assert k in p


# Rescan
def test_rescan(s):
    r = s.post(f"{API}/wallets/rescan", timeout=T)
    assert r.status_code == 202
    d = r.json()
    j = _wait_job(s, d["job_id"])
    assert j["status"] == "done" and j["processed"] == d["queued"]
    assert all(w["balance_error"] is None for w in _all_wallets(s))
