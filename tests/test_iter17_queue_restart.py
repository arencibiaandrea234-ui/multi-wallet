# Iter17: bulk-import no double-queueing, re-scan of unchecked records, jobs survive backend restart (bitcoin account).
# Lives outside /app/backend so editing it does not trigger uvicorn hot reload. Never calls DELETE /api/wallets.
import os
import secrets
import subprocess
import time

import pytest
import requests
from pymongo import MongoClient

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
MONGO_URL = os.environ.get("MONGO_URL")
DB_NAME = os.environ.get("DB_NAME")
LABEL = "zz-test"
JOB_TIMEOUT = 1800
STATE = {"jobs": [], "addrs": []}


def rand_evm():
    return "0x" + secrets.token_hex(20)


def body(addrs):
    return {"addresses": [{"address": a, "chain_type": "evm", "derivation_index": 0, "label": LABEL} for a in addrs]}


@pytest.fixture(scope="module")
def db():
    c = MongoClient(MONGO_URL)
    yield c[DB_NAME]
    c.close()


@pytest.fixture(scope="module")
def owner_id(db):
    return db.app_users.find_one({"username": "bitcoin"})["id"]


def login():
    for _ in range(60):
        try:
            r = requests.post(f"{BASE_URL}/api/auth/login", json={"username": "bitcoin", "password": "Ads102030@@"}, timeout=30)
            if r.status_code == 200:
                return r.json()["token"]
        except requests.RequestException:
            pass
        time.sleep(2)
    pytest.fail("login failed")


@pytest.fixture(scope="module")
def tok(db, owner_id):
    t = {"v": login()}
    yield t
    # teardown: wait for my jobs, then delete only zz-test wallets + my jobs
    end = time.time() + JOB_TIMEOUT
    for jid in STATE["jobs"]:
        while time.time() < end:
            j = db.import_jobs.find_one({"id": jid}, {"_id": 0, "status": 1})
            if not j or j["status"] != "running":
                break
            time.sleep(5)
    ids = [w["id"] for w in db.wallets.find({"label": LABEL, "owner_id": owner_id}, {"id": 1})]
    db.asset_cache.delete_many({"wallet_id": {"$in": ids}})
    rw = db.wallets.delete_many({"label": LABEL, "owner_id": owner_id, "id": {"$in": ids}})
    rj = db.import_jobs.delete_many({"id": {"$in": STATE["jobs"]}, "owner_id": owner_id})
    print(f"CLEANUP wallets={rw.deleted_count} jobs={rj.deleted_count}")


def H(tok):
    return {"Authorization": f"Bearer {tok['v']}"}


def imp(tok, addrs):
    r = requests.post(f"{BASE_URL}/api/wallets/bulk-import", json=body(addrs), headers=H(tok), timeout=120)
    assert r.status_code == 202, r.text
    STATE["jobs"].append(r.json()["job_id"])
    return r.json()


def job(tok, jid):
    r = requests.get(f"{BASE_URL}/api/import-jobs/{jid}", headers=H(tok), timeout=30)
    assert r.status_code == 200, r.text
    return r.json()


def wait_done(tok, jid, timeout=JOB_TIMEOUT):
    end = time.time() + timeout
    j = None
    while time.time() < end:
        j = job(tok, jid)
        if j["status"] != "running":
            return j
        time.sleep(3)
    pytest.fail(f"job {jid} not finished: {j}")


def checked(db, owner, addrs):
    return {w["address_key"]: w.get("balance_checked_at") for w in db.wallets.find(
        {"owner_id": owner, "address_key": {"$in": [a.lower() for a in addrs]}}, {"_id": 0})}


class TestQueueRestart:
    def test_01_no_double_queue(self, tok, db, owner_id):
        big = [rand_evm() for _ in range(1500)]
        rb = imp(tok, big)
        assert rb["queued"] == 1500
        small = [rand_evm() for _ in range(3)]
        STATE["small"] = small
        r1 = imp(tok, small)
        assert r1["queued"] == 3 and r1["duplicates"] == 0
        r2 = imp(tok, small)
        jb = job(tok, rb["job_id"])
        j1 = job(tok, r1["job_id"])
        print(f"big={jb} small1={j1} reimport={r2}")
        assert j1["status"] == "running", "first small job must still be active for this check to be meaningful"
        assert r2["queued"] == 0 and r2["duplicates"] == 3, r2
        j2 = job(tok, r2["job_id"])
        assert j2["status"] == "done" and j2["total"] == 0
        # all 3 still bound to first small job
        assert {w["scan_job_id"] for w in db.wallets.find({"owner_id": owner_id, "address_key": {"$in": small}})} == {r1["job_id"]}
        jb = wait_done(tok, rb["job_id"])
        assert jb["status"] == "done" and jb["processed"] == jb["total"] == 1500
        j1 = wait_done(tok, r1["job_id"])
        assert j1["status"] == "done" and j1["processed"] == 3
        assert all(checked(db, owner_id, small).values())
        assert db.wallets.count_documents({"owner_id": owner_id, "address_key": {"$in": small}}) == 3

    def test_02_unchecked_rescanned(self, tok, db, owner_id):
        small = STATE["small"]
        db.wallets.update_many({"owner_id": owner_id, "label": LABEL, "address_key": {"$in": small[:2]}}, {"$set": {"balance_checked_at": None}})
        r = imp(tok, small)
        print(f"rescan reimport={r}")
        assert r["queued"] == 2 and r["duplicates"] == 1, r
        j = wait_done(tok, r["job_id"])
        assert j["status"] == "done" and j["processed"] == j["total"] == 2
        assert all(checked(db, owner_id, small).values())
        assert db.wallets.count_documents({"owner_id": owner_id, "address_key": {"$in": small}}) == 3

    def test_03_survive_restart(self, tok, db, owner_id):
        a = [rand_evm() for _ in range(1500)]
        b = [rand_evm() for _ in range(1500)]
        ra = imp(tok, a)
        rb = imp(tok, b)
        assert ra["queued"] == 1500 and rb["queued"] == 1500
        pre_a, pre_b = job(tok, ra["job_id"]), job(tok, rb["job_id"])
        print(f"pre-restart A={pre_a} B={pre_b}")
        out = subprocess.run(["sudo", "supervisorctl", "restart", "backend"], capture_output=True, text=True)
        print("restart:", out.stdout, out.stderr)
        # wait for API
        t0 = time.time()
        while time.time() - t0 < 180:
            try:
                if requests.get(f"{BASE_URL}/api/", timeout=10).status_code < 500:
                    break
            except requests.RequestException:
                pass
            time.sleep(1)
        print(f"API back after {time.time() - t0:.1f}s")
        # race check: re-import B (still waiting/unchecked) right after the API is back -> must not double queue
        rr = imp(tok, b[:5])
        print(f"reimport right after restart={rr}")
        STATE["post_restart_reimport"] = rr
        post_a = job(tok, ra["job_id"])
        print(f"post-restart A={post_a}")
        ja = wait_done(tok, ra["job_id"])
        jb = wait_done(tok, rb["job_id"])
        print(f"final A={ja} B={jb}")
        assert ja["status"] == "done" and ja["processed"] == ja["total"] == 1500, ja
        assert jb["status"] == "done" and jb["processed"] == jb["total"], jb
        ca, cb = checked(db, owner_id, a), checked(db, owner_id, b)
        assert len(ca) == 1500 and all(ca.values()), sum(1 for v in ca.values() if not v)
        assert len(cb) == 1500 and all(cb.values()), sum(1 for v in cb.values() if not v)
        assert rr["queued"] == 0 and rr["duplicates"] == 5, f"double queued right after restart: {rr}"

    def test_04_restart_mid_job(self, tok, db, owner_id):
        # restart while job A is part-way through (processed > 0) and B waits behind it
        a = [rand_evm() for _ in range(1500)]
        b = [rand_evm() for _ in range(1500)]
        ra, rb = imp(tok, a), imp(tok, b)
        end = time.time() + 120
        while time.time() < end:
            ja = job(tok, ra["job_id"])
            if ja["processed"] > 0 or ja["status"] != "running":
                break
            time.sleep(0.3)
        print(f"pre-restart A={ja}")
        assert ja["status"] == "running" and 0 < ja["processed"] < 1500, "could not catch job mid-way"
        subprocess.run(["sudo", "supervisorctl", "restart", "backend"], capture_output=True, text=True)
        time.sleep(2)
        unchecked_after = db.wallets.count_documents({"owner_id": owner_id, "scan_job_id": ra["job_id"], "balance_checked_at": None})
        print(f"unchecked of A right after restart={unchecked_after}")
        ja = wait_done(tok, ra["job_id"])
        jb = wait_done(tok, rb["job_id"])
        print(f"final A={ja} B={jb}")
        assert ja["status"] == "done" and ja["processed"] == ja["total"] == 1500, ja
        assert jb["status"] == "done" and jb["processed"] == jb["total"] == 1500, jb
        assert all(checked(db, owner_id, a).values()) and all(checked(db, owner_id, b).values())
        assert db.wallets.count_documents({"owner_id": owner_id, "label": LABEL, "address_key": {"$in": a + b}}) == 3000
