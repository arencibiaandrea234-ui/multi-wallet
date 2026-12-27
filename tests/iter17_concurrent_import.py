# Iter17 edge: two simultaneous bulk-imports of the same new addresses (zz-test only); cleans up by id.
import os, secrets, threading, time, requests
from pymongo import MongoClient
B = os.environ["REACT_APP_BACKEND_URL"].rstrip("/")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
o = db.app_users.find_one({"username": "bitcoin"})["id"]
t = requests.post(f"{B}/api/auth/login", json={"username": "bitcoin", "password": "Ads102030@@"}).json()["token"]
addrs = ["0x" + secrets.token_hex(20) for _ in range(300)]
body = {"addresses": [{"address": a, "chain_type": "evm", "derivation_index": 0, "label": "zz-test"} for a in addrs]}
res = []
def go():
    r = requests.post(f"{B}/api/wallets/bulk-import", json=body, headers={"Authorization": f"Bearer {t}"}, timeout=120)
    res.append((r.status_code, r.text[:300]))
ths = [threading.Thread(target=go) for _ in range(2)]
[x.start() for x in ths]; [x.join() for x in ths]
print(res)
jobs = [eval(x[1].replace("null","None"))["job_id"] for x in res if x[0] == 202]
time.sleep(30)
for j in jobs: print(db.import_jobs.find_one({"id": j}, {"_id": 0}))
print("docs", db.wallets.count_documents({"owner_id": o, "address_key": {"$in": addrs}}),
      "unchecked", db.wallets.count_documents({"owner_id": o, "address_key": {"$in": addrs}, "balance_checked_at": None}))
orph = db.wallets.distinct("scan_job_id", {"owner_id": o, "address_key": {"$in": addrs}})
print("scan_job_ids", orph, "existing jobs", [j for j in orph if db.import_jobs.find_one({"id": j})])
ids = [w["id"] for w in db.wallets.find({"owner_id": o, "label": "zz-test", "address_key": {"$in": addrs}}, {"id": 1})]
db.asset_cache.delete_many({"wallet_id": {"$in": ids}})
print("cleanup", db.wallets.delete_many({"id": {"$in": ids}, "label": "zz-test"}).deleted_count,
      db.import_jobs.delete_many({"id": {"$in": jobs}, "owner_id": o}).deleted_count)
