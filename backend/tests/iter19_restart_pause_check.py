# Iter19: 2 back-to-back bulk-import jobs x N EVM addresses; pause job 2 while waiting, restart backend,
# verify both done, processed==total (never > total), paused=false, all wallets checked. Run: python iter19_restart_pause_check.py [N]
import os, sys, time, json, secrets, subprocess
import requests
from pymongo import MongoClient

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 1500


def login():
    for _ in range(30):
        try:
            r = requests.post(f"{BASE}/auth/login", json={"username": "bitcoin", "password": "Ads102030@@"}, timeout=10)
            if r.status_code == 200:
                return {"Authorization": f"Bearer {r.json()['token']}"}
        except Exception:
            pass
        time.sleep(2)
    raise SystemExit("login failed")


H = login()
jobs = []
for j in range(2):
    addrs = ["0x" + secrets.token_hex(20) for _ in range(N)]
    t = time.time()
    r = requests.post(f"{BASE}/wallets/bulk-import", headers=H, json={"addresses": [
        {"address": a, "chain_type": "evm", "derivation_index": i, "label": "zz-test"} for i, a in enumerate(addrs)]})
    print("import", j, r.status_code, r.json(), f"{(time.time()-t)*1000:.0f}ms")
    jobs.append(r.json()["job_id"])
json.dump(jobs, open("/tmp/iter19_jobs.json", "w"))

time.sleep(2)
js = {x["id"]: x for x in requests.get(f"{BASE}/import-jobs?ids={','.join(jobs)}", headers=H).json()}
print("before pause job2:", {k: js[jobs[1]][k] for k in ("status", "waiting", "paused", "processed")})
r = requests.post(f"{BASE}/import-jobs/{jobs[1]}/pause", headers=H)
print("pause", r.status_code, {k: r.json().get(k) for k in ("status", "waiting", "paused", "processed")})
time.sleep(3)
print("restarting backend ...")
subprocess.run(["sudo", "supervisorctl", "restart", "backend"], check=False)
t_restart = time.time()
H = login()
print(f"backend back after {time.time()-t_restart:.1f}s")

db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))["test_database"]
t0 = time.time()
last = None
over_total = []
while True:
    try:
        r = requests.get(f"{BASE}/import-jobs?ids={','.join(jobs)}", headers=H, timeout=30)
        js = {x["id"]: x for x in r.json()}
    except Exception as e:
        print("poll err", e); time.sleep(2); continue
    seq = [(js[i]["status"], js[i]["waiting"], js[i].get("paused"), js[i]["processed"], js[i]["total"]) for i in jobs]
    for s in seq:
        if s[3] > s[4]:
            over_total.append(s)
    if seq != last:
        print(f"{time.time()-t0:6.1f}s", seq)
        last = seq
    if all(js[i]["status"] != "running" for i in jobs):
        break
    if time.time() - t0 > 900:
        print("TIMEOUT"); break
    time.sleep(2)

print("elapsed after restart", round(time.time() - t0, 1))
print("over_total samples", len(over_total))
for i in jobs:
    d = db.import_jobs.find_one({"id": i}, {"_id": 0})
    unchecked = db.wallets.count_documents({"scan_job_id": i, "balance_checked_at": None})
    errs = db.wallets.count_documents({"scan_job_id": i, "balance_error": {"$ne": None}})
    print("JOB", i, {k: d.get(k) for k in ("status", "processed", "total", "paused", "waiting", "with_balance")}, "unchecked", unchecked, "balance_error", errs)
