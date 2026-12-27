# Iter16: bulk-import re-scans never-checked wallets + FIFO per-account job queue (bitcoin secondary account).
# Uses explicit Bearer header (overrides conftest admin token injection). Never calls DELETE /api/wallets.
import os
import secrets
import time
from datetime import datetime, timezone

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "test_database")
LABEL = "zz-test"
JOB_TIMEOUT = int(os.environ.get("ITER16_JOB_TIMEOUT", "3600"))

STATE = {"addrs": [], "jobs": [], "start": datetime.now(timezone.utc).isoformat()}


def rand_evm():
    return "0x" + secrets.token_hex(20)


def items(addrs, chain="evm"):
    return {"addresses": [{"address": a, "chain_type": chain, "derivation_index": 0, "label": LABEL} for a in addrs]}


@pytest.fixture(scope="module")
def db():
    c = MongoClient(MONGO_URL)
    yield c[DB_NAME]
    c.close()


@pytest.fixture(scope="module")
def s(db):
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"username": "bitcoin", "password": "Ads102030@@"}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code} {r.text}")
    tok = r.json()["token"]
    sess = requests.Session()
    _orig = sess.request

    def _req(method, url, *a, **kw):
        # conftest injects the admin token via per-request headers.setdefault -> pass ours explicitly per request
        h = dict(kw.pop("headers", None) or {})
        h["Authorization"] = f"Bearer {tok}"
        return _orig(method, url, *a, headers=h, **kw)

    sess.request = _req
    yield sess
    # teardown: wait for my jobs to finish (asset_cache upserts would otherwise recreate rows), then clean up by id
    deadline = time.time() + JOB_TIMEOUT
    for jid in STATE["jobs"]:
        while time.time() < deadline:
            j = db.import_jobs.find_one({"id": jid}, {"_id": 0, "status": 1})
            if not j or j["status"] != "running":
                break
            time.sleep(10)
    owner = db.app_users.find_one({"username": "bitcoin"})["id"]
    keys = list({a.lower() for a in STATE["addrs"]})
    ids = [w["id"] for w in db.wallets.find({"owner_id": owner, "label": LABEL, "address_key": {"$in": keys}}, {"id": 1})]
    db.asset_cache.delete_many({"wallet_id": {"$in": ids}})
    rw = db.wallets.delete_many({"id": {"$in": ids}})
    rj = db.import_jobs.delete_many({"id": {"$in": STATE["jobs"]}, "owner_id": owner})
    print(f"CLEANUP wallets={rw.deleted_count} jobs={rj.deleted_count}")
    sess.post(f"{BASE_URL}/api/auth/logout", timeout=30)


@pytest.fixture(scope="module")
def owner_id(db):
    return db.app_users.find_one({"username": "bitcoin"})["id"]


def post_import(s, addrs, chain="evm"):
    r = s.post(f"{BASE_URL}/api/wallets/bulk-import", json=items(addrs, chain), timeout=60)
    if r.status_code == 202:
        STATE["jobs"].append(r.json()["job_id"])
    return r


def get_job(s, jid):
    r = s.get(f"{BASE_URL}/api/import-jobs/{jid}", timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def wait_done(s, jid, timeout=JOB_TIMEOUT):
    end = time.time() + timeout
    while time.time() < end:
        j = get_job(s, jid)
        if j["status"] != "running":
            return j
        time.sleep(5)
    pytest.fail(f"job {jid} not finished after {timeout}s: {j}")


def checked(db, owner, addrs):
    return {w["address_key"]: w.get("balance_checked_at") for w in db.wallets.find(
        {"owner_id": owner, "address_key": {"$in": [a.lower() for a in addrs]}}, {"_id": 0})}


class TestRescanUnchecked:
    def test_05_regression_invalid_and_scope(self, s):
        sol = "So11111111111111111111111111111111111111112"
        tron = "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t"
        bad = "0x123"
        body = {"addresses": [
            {"address": sol, "chain_type": "solana", "derivation_index": 0, "label": LABEL},
            {"address": tron, "chain_type": "tron", "derivation_index": 0, "label": LABEL},
            {"address": bad, "chain_type": "evm", "derivation_index": 0, "label": LABEL},
        ]}
        r = s.post(f"{BASE_URL}/api/wallets/bulk-import", json=body, timeout=60)
        assert r.status_code == 422, r.text
        a = rand_evm()
        STATE["addrs"].append(a)
        body["addresses"].append({"address": a, "chain_type": "evm", "derivation_index": 0, "label": LABEL})
        r = s.post(f"{BASE_URL}/api/wallets/bulk-import", json=body, timeout=60)
        assert r.status_code == 202, r.text
        STATE["jobs"].append(r.json()["job_id"])
        d = r.json()
        assert d["invalid"] == 3 and d["queued"] == 1 and d["duplicates"] == 0
        r = s.get(f"{BASE_URL}/api/wallets?limit=5", timeout=60)
        assert r.status_code == 200 and r.json()["total"] >= 90000 and "_id" not in r.json()["items"][0]
        assert all(i["owner_id"] != "admin" for i in r.json()["items"])

    def test_06_reimport_while_still_queued(self, s):
        # Observational: wallets queued in an active job (unchecked) are re-queued again on re-import
        addrs = [rand_evm() for _ in range(3)]
        STATE["addrs"] += addrs
        r1 = post_import(s, addrs)
        assert r1.status_code == 202 and r1.json()["queued"] == 3
        r2 = post_import(s, addrs)
        assert r2.status_code == 202
        print(f"OBSERVATION re-import while first job pending: {r2.json()}")
        STATE["double_queue"] = r2.json()

    def test_01_fresh_import(self, s, db, owner_id):
        addrs = [rand_evm() for _ in range(4)]
        STATE["addrs"] += addrs
        STATE["four"] = addrs
        r = post_import(s, addrs)
        assert r.status_code == 202, r.text
        d = r.json()
        assert d["queued"] == 4 and d["duplicates"] == 0 and d["invalid"] == 0
        j0 = get_job(s, d["job_id"])
        print(f"job right after create: status={j0['status']} waiting={j0['waiting']}")
        t = time.time()
        j = wait_done(s, d["job_id"])
        print(f"step1 job done after {time.time()-t:.0f}s: {j}")
        assert j["status"] == "done" and j["processed"] == 4 and j["waiting"] is False
        assert j["owner_id"] == owner_id
        c = checked(db, owner_id, addrs)
        assert len(c) == 4 and all(v for v in c.values()), c

    def test_02_reimport_all_checked(self, s):
        r = post_import(s, STATE["four"])
        assert r.status_code == 202, r.text
        d = r.json()
        assert d["queued"] == 0 and d["duplicates"] == 4
        j = get_job(s, d["job_id"])
        assert j["status"] == "done" and j["waiting"] is False and j["total"] == 0

    def test_03_reset_two_then_reimport(self, s, db, owner_id):
        two = [a.lower() for a in STATE["four"][:2]]
        res = db.wallets.update_many({"owner_id": owner_id, "label": LABEL, "address_key": {"$in": two}},
                                     {"$set": {"balance_checked_at": None}})
        assert res.modified_count == 2
        r = post_import(s, STATE["four"])
        assert r.status_code == 202, r.text
        d = r.json()
        assert d["queued"] == 2 and d["duplicates"] == 2, d
        j = wait_done(s, d["job_id"])
        assert j["status"] == "done" and j["processed"] == 2 and j["total"] == 2
        c = checked(db, owner_id, STATE["four"])
        assert all(c[k] for k in two), c
        # no duplicate wallet docs created
        assert db.wallets.count_documents({"owner_id": owner_id, "address_key": {"$in": [a.lower() for a in STATE["four"]]}}) == 4

    def test_04_fifo_three_jobs(self, s, db):
        jids = []
        for _ in range(3):
            addrs = [rand_evm() for _ in range(3)]
            STATE["addrs"] += addrs
            r = post_import(s, addrs)
            assert r.status_code == 202 and r.json()["queued"] == 3
            jids.append(r.json()["job_id"])
        snap = [get_job(s, j) for j in jids]
        print("FIFO snapshot:", [(x["status"], x["waiting"], x["processed"]) for x in snap])
        assert snap[1]["waiting"] is True and snap[2]["waiting"] is True
        # track order of completion / waiting transitions
        done_at, started_at = {}, {}
        end = time.time() + JOB_TIMEOUT
        while time.time() < end and len(done_at) < 3:
            for i, jid in enumerate(jids):
                x = get_job(s, jid)
                if not x["waiting"] and i not in started_at:
                    started_at[i] = time.time()
                if x["status"] != "running" and i not in done_at:
                    done_at[i] = time.time()
                    assert x["status"] == "done", x
                # a later job must never run while an earlier one is still running
                if i > 0 and not x["waiting"] and (i - 1) not in done_at:
                    prev = get_job(s, jids[i - 1])
                    assert prev["status"] != "running", f"job {i} started before job {i-1} finished"
            time.sleep(2)
        assert len(done_at) == 3
        assert done_at[0] <= done_at[1] <= done_at[2], done_at
