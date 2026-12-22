# Bulk import with chain_type (EVM + Solana) - iteration 8
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
T = 120
EVM = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"
SOL = "HAgk14JpMQLgt6rVgv7cBQFJWFto5Dqxi472uT3DKpqk"
CREATED = []


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    r = sess.post(f"{API}/auth/login", json={"username": "donas", "password": "Ads102030@@"}, timeout=T)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    sess.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    yield sess
    for wid in CREATED:
        sess.delete(f"{API}/wallets/{wid}", timeout=T)


def _wallets(s):
    return s.get(f"{API}/wallets", params={"limit": 500}, timeout=T).json()["items"]


def _wait_job(s, job_id, timeout=120):
    end = time.time() + timeout
    while time.time() < end:
        j = s.get(f"{API}/import-jobs/{job_id}", timeout=T).json()
        if j["status"] != "running":
            return j
        time.sleep(2)
    pytest.fail("job did not finish")


# Mixed EVM + Solana import persists chain_type/networks and balances
def test_mixed_import(s):
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": [
        {"address": EVM, "derivation_index": 0, "chain_type": "evm", "label": "TEST_EVM"},
        {"address": SOL, "derivation_index": 0, "chain_type": "solana", "label": "TEST_SOL"},
    ]}, timeout=T)
    assert r.status_code == 202, r.text
    d = r.json()
    assert d["queued"] == 2 and d["invalid"] == 0 and d["duplicates"] == 0
    job = _wait_job(s, d["job_id"])
    assert job["status"] == "done" and job["processed"] == 2
    ws = {w["address"]: w for w in _wallets(s)}
    assert EVM in ws and SOL in ws
    CREATED.extend([ws[EVM]["id"], ws[SOL]["id"]])
    e, so = ws[EVM], ws[SOL]
    assert e["chain_type"] == "evm" and len(e["networks"]) == 20
    assert so["chain_type"] == "solana" and so["networks"] == ["solana-mainnet"]
    assert so["label"] == "TEST_SOL" and so["source"] == "seed_import"
    assert so["balance_checked_at"] and so["balance_error"] is None
    assert so["balance_usd"] > 0, so
    assert e["balance_checked_at"] is not None
    print("EVM bal", e["balance_usd"], "SOL bal", so["balance_usd"])


# Solana address is case-sensitive: re-import is duplicate; EVM re-import lowercase is duplicate
def test_duplicates(s):
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": [
        {"address": EVM.lower(), "derivation_index": 0, "chain_type": "evm"},
        {"address": SOL, "derivation_index": 0, "chain_type": "solana"},
    ]}, timeout=T)
    assert r.status_code == 202, r.text
    assert r.json()["duplicates"] == 2 and r.json()["queued"] == 0


# Mismatched chain_type is counted invalid, no 500
def test_mismatch_invalid(s):
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": [
        {"address": SOL, "derivation_index": 0, "chain_type": "evm"},
        {"address": EVM, "derivation_index": 0, "chain_type": "solana"},
    ]}, timeout=T)
    assert r.status_code == 422, r.text
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": [
        {"address": SOL, "derivation_index": 0, "chain_type": "evm"},
        {"address": "0x0000000000000000000000000000000000000001", "derivation_index": 0, "chain_type": "evm", "label": "TEST_X"},
    ]}, timeout=T)
    assert r.status_code == 202, r.text
    assert r.json()["invalid"] == 1 and r.json()["queued"] == 1
    _wait_job(s, r.json()["job_id"])
    for w in _wallets(s):
        if w["address"] == "0x0000000000000000000000000000000000000001":
            CREATED.append(w["id"])


# Default chain_type is evm; unknown chain_type invalid
def test_default_and_unknown(s):
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": [
        {"address": SOL, "derivation_index": 0},
    ]}, timeout=T)
    assert r.status_code == 422
    r = s.post(f"{API}/wallets/bulk-import", json={"addresses": [
        {"address": SOL, "derivation_index": 0, "chain_type": "bitcoin"},
    ]}, timeout=T)
    assert r.status_code == 422


# CSV export includes the solana wallet with tipo=solana
def test_csv_has_solana(s):
    r = s.get(f"{API}/wallets/export.csv", timeout=T)
    assert r.status_code == 200
    assert SOL in r.text and ",solana," in r.text


# Solana wallet assets endpoint works
def test_solana_assets(s):
    sol = next(w for w in _wallets(s) if w["address"] == SOL)
    r = s.get(f"{API}/wallets/{sol['id']}/assets", timeout=T)
    assert r.status_code == 200, r.text
    assert r.json()["total_usd"] > 0
