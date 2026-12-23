# Load test: BTC bulk import error rate + pause/resume behaviour. Cleans up created wallets by id.
import json, os, subprocess, sys, time, requests
from pymongo import MongoClient

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
mode = sys.argv[1]  # "rate" or "pause"
n = int(sys.argv[2])
s = requests.Session()
tok = s.post(f"{BASE}/api/auth/login", json={"username": "donas", "password": "Ads102030@@"}).json()["token"]
s.headers["Authorization"] = f"Bearer {tok}"
gen = json.loads(subprocess.check_output(["node", "/app/tests/gen_btc.cjs", str(n)]))
addrs = gen["addresses"]
db = MongoClient("mongodb://localhost:27017")["test_database"]
before = db.wallets.count_documents({})
r = s.post(f"{BASE}/api/wallets/bulk-import", json={"addresses": addrs})
print("bulk-import", r.status_code, r.json())
job = r.json()["job_id"]
t0 = time.time()
ids = [w["id"] for w in db.wallets.find({"address": {"$in": [a["address"] for a in addrs]}}, {"id": 1})]
print("created wallets", len(ids), "db before", before)
try:
    if mode == "pause":
        time.sleep(4)
        j = s.get(f"{BASE}/api/import-jobs/{job}").json(); print("pre-pause", j["processed"], j["paused"])
        p = s.post(f"{BASE}/api/import-jobs/{job}/pause"); print("pause", p.status_code, p.json().get("paused"), p.json().get("processed"))
        samples = []
        for _ in range(8):
            time.sleep(2)
            j = s.get(f"{BASE}/api/import-jobs/{job}").json(); samples.append(j["processed"])
        print("while paused processed samples:", samples, "paused flag:", j["paused"], "status", j["status"])
        rs = s.post(f"{BASE}/api/import-jobs/{job}/resume"); print("resume", rs.status_code, rs.json().get("paused"))
    while True:
        jr = s.get(f"{BASE}/api/import-jobs/{job}")
        if jr.status_code != 200:
            print("job GET", jr.status_code, jr.text); j = {}; break
        j = jr.json()
        if j["status"] != "running" or time.time() - t0 > 280:
            break
        time.sleep(3)
    print("final job", j, "elapsed", round(time.time() - t0, 1))
    errs = db.wallets.count_documents({"id": {"$in": ids}, "balance_error": {"$ne": None}})
    checked = db.wallets.count_documents({"id": {"$in": ids}, "balance_checked_at": {"$ne": None}})
    print(f"checked={checked}/{len(ids)} errors={errs} rate={errs/max(1,len(ids)):.1%}")
    # 404 after done
    print("pause after done:", s.post(f"{BASE}/api/import-jobs/{job}/pause").status_code)
    print("pause unknown:", s.post(f"{BASE}/api/import-jobs/nonexistent/pause").status_code)
finally:
    for i in ids:
        s.delete(f"{BASE}/api/wallets/{i}")
    db.import_jobs.delete_one({"id": job})
    print("cleanup done; db after", db.wallets.count_documents({}))
