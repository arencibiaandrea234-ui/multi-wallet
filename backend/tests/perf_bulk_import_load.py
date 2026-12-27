# Load/perf check: 3 back-to-back bulk-import jobs x N random EVM addresses (bitcoin account),
# FIFO per account, latency of read endpoints while jobs run. Run: python perf_bulk_import_load.py [N]
import os, sys, time, json, secrets, statistics, threading
import requests

BASE = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
N = int(sys.argv[1]) if len(sys.argv) > 1 else 1500


def login():
    r = requests.post(f"{BASE}/auth/login", json={"username": "bitcoin", "password": "Ads102030@@"})
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


H = login()
addrs_all = []
job_ids = []
for j in range(3):
    addrs = ["0x" + secrets.token_hex(20) for _ in range(N)]
    addrs_all.append(addrs)
    t = time.time()
    r = requests.post(f"{BASE}/wallets/bulk-import", headers=H, json={"addresses": [
        {"address": a, "chain_type": "evm", "derivation_index": i, "label": "zz-test"} for i, a in enumerate(addrs)]})
    print("import", j, r.status_code, r.json(), f"{time.time()-t:.2f}s")
    job_ids.append(r.json()["job_id"])
json.dump({"jobs": job_ids, "addrs": addrs_all}, open("/tmp/perf_jobs.json", "w"))

lat = {"portfolio": [], "wallets": [], "jobs_batch": [], "export": []}
urls = {
    "portfolio": f"{BASE}/portfolio",
    "wallets": f"{BASE}/wallets?limit=50",
    "jobs_batch": f"{BASE}/import-jobs?ids={','.join(job_ids)}",
    "export": f"{BASE}/wallets/export.csv?balance=funded",
}
fifo_violations = []
t0 = time.time()
last = None
while True:
    for k, u in urls.items():
        t = time.time()
        r = requests.get(u, headers=H, timeout=30)
        lat[k].append(time.time() - t)
        if r.status_code != 200:
            print("ERR", k, r.status_code, r.text[:200])
        if k == "jobs_batch":
            jobs = {j["id"]: j for j in r.json()}
            seq = [(jobs[i]["status"], jobs[i]["waiting"], jobs[i]["processed"]) for i in job_ids]
            running_active = [i for i, s in enumerate(seq) if s[0] == "running" and not s[1]]
            if len(running_active) > 1:
                fifo_violations.append(seq)
            # later job active while earlier still running -> violation
            for a in range(3):
                for b in range(a + 1, 3):
                    if seq[b][0] == "running" and not seq[b][1] and seq[a][0] == "running":
                        fifo_violations.append(seq)
            if seq != last:
                print(f"{time.time()-t0:6.1f}s", seq)
                last = seq
    if all(jobs[i]["status"] != "running" for i in job_ids):
        break
    if time.time() - t0 > 1500:
        print("TIMEOUT")
        break
    time.sleep(1)

print("total elapsed", round(time.time() - t0, 1))
for k, v in lat.items():
    v2 = sorted(v)
    print(f"{k:10s} n={len(v)} p50={statistics.median(v)*1000:.0f}ms p95={v2[int(len(v2)*0.95)-1]*1000:.0f}ms max={max(v)*1000:.0f}ms")
print("fifo_violations", len(fifo_violations), fifo_violations[:3])
print("final", json.dumps([{k: j[k] for k in ("status", "processed", "total", "with_balance", "waiting")} for j in requests.get(urls["jobs_batch"], headers=H).json()]))
