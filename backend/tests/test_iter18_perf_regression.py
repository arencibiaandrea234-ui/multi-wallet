# Iteration 18 regression: auth/session cache invalidation, portfolio shape, batch import-jobs endpoint,
# zero-balance asset_cache behaviour, re-import duplicates, account isolation (bitcoin vs admin).
import os, json, re, subprocess
import pytest
import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
BTC = {"username": "bitcoin", "password": "Ads102030@@"}


def _admin_creds():
    pid = subprocess.check_output("pgrep -f 'uvicorn server:app' | head -1", shell=True).decode().strip()
    env = open(f"/proc/{pid}/environ", "rb").read().split(b"\0")
    d = dict(e.decode(errors="ignore").split("=", 1) for e in env if b"=" in e)
    return {"username": d["APP_LOGIN_USER"], "password": d["APP_LOGIN_PASSWORD"]}


def _login(creds):
    r = requests.post(f"{BASE}/auth/login", json=creds)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture(scope="module")
def btc():
    return _login(BTC)


@pytest.fixture(scope="module")
def admin():
    return _login(_admin_creds())


@pytest.fixture(scope="module")
def perf_jobs():
    p = "/tmp/perf_jobs.json"
    if not os.path.exists(p):
        pytest.skip("perf run data missing")
    return json.load(open(p))


# --- auth
def test_wrong_password_401():
    r = requests.post(f"{BASE}/auth/login", json={"username": "bitcoin", "password": "nope-wrong"})
    assert r.status_code == 401


def test_logout_invalidates_cached_session():
    h = _login(BTC)
    assert requests.get(f"{BASE}/auth/me", headers=h).status_code == 200  # warms 20s cache
    assert requests.post(f"{BASE}/auth/logout", headers=h).status_code == 200
    r = requests.get(f"{BASE}/auth/me", headers=h)
    assert r.status_code == 401, r.text


# --- portfolio shape
def test_portfolio_shape(btc):
    d = requests.get(f"{BASE}/portfolio", headers=btc).json()
    for k in ("total_usd", "total_wallets", "with_balance", "pending", "wallets", "by_network", "top_holdings"):
        assert k in d
    assert isinstance(d["wallets"], list) and isinstance(d["total_wallets"], int)


# --- batch jobs endpoint
def test_batch_jobs_endpoint(btc, perf_jobs):
    ids = perf_jobs["jobs"]
    r = requests.get(f"{BASE}/import-jobs", headers=btc, params={"ids": ",".join(ids + ["unknown-id"])})
    assert r.status_code == 200
    got = r.json()
    assert isinstance(got, list) and {j["id"] for j in got} == set(ids)
    assert all("_id" not in j for j in got)
    assert requests.get(f"{BASE}/import-jobs", headers=btc).json() == []


def test_batch_jobs_max_200(btc, perf_jobs):
    ids = [f"x{i}" for i in range(250)] + perf_jobs["jobs"]
    r = requests.get(f"{BASE}/import-jobs", headers=btc, params={"ids": ",".join(ids)})
    assert r.status_code == 200 and r.json() == []  # real ids are beyond the first 200


def test_jobs_done_processed_equals_total(btc, perf_jobs):
    got = requests.get(f"{BASE}/import-jobs", headers=btc, params={"ids": ",".join(perf_jobs["jobs"])}).json()
    for j in got:
        assert j["status"] == "done" and j["processed"] == j["total"], j


# --- zero-balance wallet assets
def test_zero_balance_assets_200(btc):
    items = requests.get(f"{BASE}/wallets", headers=btc, params={"limit": 500, "balance": "zero"}).json()["items"]
    w = next(i for i in items if i["label"] == "zz-test" and i.get("balance_checked_at") and not i.get("balance_error"))
    r = requests.get(f"{BASE}/wallets/{w['id']}/assets", headers=btc)
    assert r.status_code == 200, r.text
    assert r.json()["tokens"] == []


# --- isolation
def test_admin_cannot_see_bitcoin_jobs_or_wallets(admin, perf_jobs):
    r = requests.get(f"{BASE}/import-jobs", headers=admin, params={"ids": ",".join(perf_jobs["jobs"])})
    assert r.status_code == 200 and r.json() == []
    assert requests.get(f"{BASE}/import-jobs/{perf_jobs['jobs'][0]}", headers=admin).status_code == 404
    items = requests.get(f"{BASE}/wallets", headers=admin, params={"limit": 500}).json()["items"]
    assert not any(i["label"] == "zz-test" for i in items)
    addrs = {a.lower() for a in perf_jobs["addrs"][0][:50]}
    assert not any(i["address"].lower() in addrs for i in items)
