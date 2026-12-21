import requests, time, sys

BASE = [l.split("=", 1)[1].strip() for l in open("/app/frontend/.env") if l.startswith("REACT_APP_BACKEND_URL")][0] + "/api"
EVM = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"
EVM2 = "0x742d35Cc6634C0532925a3b844Bc454e4438f44e"
SOL = "9WzDXwBbmkg8ZTbNMqUxvQRAyrZzDsGYdLVL9zYtAWWM"
BULK = ["0x71C7656EC7ab88b098defB751B7401B5f6d8976F", "0xde0B295669a9FD93d5F28D9Ec85E40f4cb697BAe",
        "0x52908400098527886E0F7030069857D2E4169EE7"]
res = []


def chk(name, cond, info=""):
    res.append((name, bool(cond)))
    print(("PASS" if cond else "FAIL"), name, info if not cond else "")


def req(m, p, **kw):
    return requests.request(m, BASE + p, timeout=90, **kw)


# 1
r = req("GET", "/networks")
chk("networks", r.status_code == 200 and len(r.json()) == 8 and {"id", "name", "type"} <= set(r.json()[0]), r.text[:200])

# start clean state check
r = req("GET", "/wallets")
print("initial total", r.json()["total"])

# 2
r = req("POST", "/wallets", json={"label": "Teste", "address": EVM, "networks": ["eth-mainnet"]})
chk("create evm", r.status_code == 201 and r.json()["chain_type"] == "evm" and "address_key" not in r.json(), r.text)
evm_id = r.json().get("id")
r = req("POST", "/wallets", json={"label": "Teste Sol", "address": SOL, "networks": ["solana-mainnet"]})
chk("create solana", r.status_code == 201 and r.json()["chain_type"] == "solana", r.text)
sol_id = r.json().get("id")
r = req("POST", "/wallets", json={"label": "Multi", "address": EVM2, "networks": ["eth-mainnet", "base-mainnet", "eth-mainnet"]})
chk("create evm multi dedupe nets", r.status_code == 201 and r.json()["networks"] == ["eth-mainnet", "base-mainnet"], r.text)
evm2_id = r.json().get("id")

# 12 validations
r = req("POST", "/wallets", json={"label": "X", "address": "not-an-address", "networks": ["eth-mainnet"]})
chk("invalid address 422", r.status_code == 422, r.text)
r = req("POST", "/wallets", json={"label": "X", "address": "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", "networks": ["eth-mainnet"]})
chk("bitcoin addr 422", r.status_code == 422, r.text)
r = req("POST", "/wallets", json={"label": "X", "address": "0x71C7656EC7ab88b098defB751B7401B5f6d8976F", "networks": ["solana-mainnet"]})
chk("evm addr + solana net 422", r.status_code == 422, r.text)
r = req("POST", "/wallets", json={"label": "X", "address": SOL, "networks": ["eth-mainnet"]})
chk("sol addr + evm net 422", r.status_code == 422, r.text)
r = req("POST", "/wallets", json={"label": "X", "address": "0x71C7656EC7ab88b098defB751B7401B5f6d8976F", "networks": ["fake-net"]})
chk("unknown net 422", r.status_code == 422, r.text)
r = req("POST", "/wallets", json={"label": "   ", "address": "0x71C7656EC7ab88b098defB751B7401B5f6d8976F", "networks": ["eth-mainnet"]})
chk("blank label 422", r.status_code == 422, r.text)
r = req("POST", "/wallets", json={"label": "", "address": "0x71C7656EC7ab88b098defB751B7401B5f6d8976F", "networks": ["eth-mainnet"]})
chk("empty label 422", r.status_code == 422, r.text)
r = req("POST", "/wallets", json={"label": "X", "address": "0x71C7656EC7ab88b098defB751B7401B5f6d8976F", "networks": []})
chk("empty networks 422", r.status_code == 422, r.text)
r = req("POST", "/wallets", json={"label": "Dup", "address": EVM, "networks": ["eth-mainnet"]})
chk("dup 409", r.status_code == 409, r.text)
r = req("POST", "/wallets", json={"label": "Dup", "address": EVM.lower(), "networks": ["eth-mainnet"]})
chk("dup case-insensitive 409", r.status_code == 409, r.text)
r = req("POST", "/wallets", json={"label": "Dup", "address": SOL, "networks": ["solana-mainnet"]})
chk("dup solana 409", r.status_code == 409, r.text)

# 3
r = req("GET", "/wallets")
j = r.json()
chk("list wallets", r.status_code == 200 and j["total"] == 3 and len(j["items"]) == 3, r.text[:300])
r = req("GET", "/wallets", params={"skip": 1, "limit": 1, "sort": "created"})
chk("pagination", r.status_code == 200 and len(r.json()["items"]) == 1 and r.json()["total"] == 3, r.text[:300])
r = req("GET", "/wallets", params={"balance": "zero"})
chk("filter zero", r.status_code == 200 and r.json()["total"] == 3, r.text[:300])
r = req("GET", "/wallets", params={"balance": "funded"})
print("funded before assets", r.json()["total"])
r = req("GET", "/wallets", params={"limit": 0})
chk("limit 0 -> 422", r.status_code == 422)
r = req("GET", f"/wallets/{evm_id}")
chk("get wallet", r.status_code == 200 and r.json()["id"] == evm_id)
r = req("GET", "/wallets/nonexistent")
chk("get missing 404", r.status_code == 404)

# 4
r = req("GET", f"/wallets/{evm_id}/assets")
ok = r.status_code == 200 and "tokens" in r.json()
chk("evm assets (Alchemy)", ok, f"{r.status_code} {r.text[:400]}")
if ok:
    j = r.json()
    print("  tokens:", len(j["tokens"]), "total_usd", j["total_usd"], "cached", j["cached"], "partial", j.get("partial_errors"))
    r2 = req("GET", f"/wallets/{evm_id}/assets")
    chk("assets cached", r2.status_code == 200 and r2.json()["cached"] is True)
    r3 = req("GET", f"/wallets/{evm_id}/assets", params={"refresh": "true"})
    chk("assets refresh", r3.status_code == 200 and r3.json()["cached"] is False, r3.text[:200])
    w = req("GET", f"/wallets/{evm_id}").json()
    chk("wallet balance updated", w["balance_checked_at"] is not None and w["balance_usd"] == j["total_usd"], str(w))
r = req("GET", f"/wallets/{sol_id}/assets")
chk("solana assets (Alchemy)", r.status_code == 200 and "tokens" in r.json(), f"{r.status_code} {r.text[:400]}")
if r.status_code == 200:
    print("  sol tokens:", len(r.json()["tokens"]), r.json().get("partial_errors"))
r = req("GET", "/wallets/nonexistent/assets")
chk("assets missing 404", r.status_code == 404)

# 5
r = req("GET", f"/wallets/{evm_id}/transfers", params={"limit": 5})
chk("evm transfers", r.status_code == 200, f"{r.status_code} {r.text[:400]}")
if r.status_code == 200:
    print("  keys:", list(r.json().keys()), "n=", len(r.json().get("transfers", r.json().get("items", []))))
r = req("GET", f"/wallets/{evm_id}/transfers", params={"networks": "base-mainnet"})
chk("transfers net not in wallet 422", r.status_code == 422, r.text[:200])
r = req("GET", f"/wallets/{sol_id}/transfers", params={"limit": 5})
chk("solana transfers", r.status_code == 200, f"{r.status_code} {r.text[:400]}")
r = req("GET", "/wallets/nonexistent/transfers")
chk("transfers missing 404", r.status_code == 404)

# 6
r = req("PATCH", f"/wallets/{evm2_id}", json={"label": "Renomeada"})
chk("patch label", r.status_code == 200 and r.json()["label"] == "Renomeada", r.text)
r = req("PATCH", f"/wallets/{evm2_id}", json={"networks": ["eth-mainnet", "polygon-mainnet"]})
chk("patch networks", r.status_code == 200 and r.json()["networks"] == ["eth-mainnet", "polygon-mainnet"], r.text)
r = req("PATCH", f"/wallets/{evm2_id}", json={"networks": ["solana-mainnet"]})
chk("patch incompatible net 422", r.status_code == 422, r.text)
r = req("PATCH", f"/wallets/{evm2_id}", json={"label": "  "})
chk("patch blank label 422", r.status_code == 422, r.text)
r = req("PATCH", "/wallets/nonexistent", json={"label": "A"})
chk("patch missing 404", r.status_code == 404)

# 7
r = req("DELETE", f"/wallets/{evm2_id}")
chk("delete wallet 204", r.status_code == 204, r.text)
r = req("GET", f"/wallets/{evm2_id}")
chk("deleted gone 404", r.status_code == 404)
r = req("DELETE", f"/wallets/{evm2_id}")
chk("delete again 404", r.status_code == 404)

# 8/9
items = [{"address": a, "derivation_index": i} for i, a in enumerate(BULK)]
items.append({"address": BULK[0], "derivation_index": 5})  # dup in payload
items.append({"address": "garbage", "derivation_index": 6})  # invalid
items.append({"address": EVM, "derivation_index": 7})  # already exists
r = req("POST", "/wallets/bulk-import", json={"addresses": items})
chk("bulk import 202", r.status_code == 202, r.text)
bj = r.json()
print("  ", bj)
chk("bulk counts", bj.get("queued") == 3 and bj.get("duplicates") == 2 and bj.get("invalid") == 1, str(bj))
job = None
for _ in range(60):
    job = req("GET", f"/import-jobs/{bj['job_id']}").json()
    if job["status"] != "running":
        break
    time.sleep(3)
print("  job", job)
chk("job done", job and job["status"] == "done" and job["processed"] == 3, str(job))
r = req("GET", "/import-jobs/nonexistent")
chk("job missing 404", r.status_code == 404)
r = req("POST", "/wallets/bulk-import", json={"addresses": []})
chk("bulk empty 422", r.status_code == 422)
r = req("POST", "/wallets/bulk-import", json={"addresses": [{"address": "garbage", "derivation_index": 0}]})
print("  all-invalid bulk:", r.status_code, r.text[:200])
r = req("POST", "/wallets/bulk-import", json={"addresses": [{"address": BULK[0], "derivation_index": 0}]})
chk("bulk all-existing 202 w/ queued 0", r.status_code == 202 and r.json()["queued"] == 0, r.text)
w = req("GET", "/wallets", params={"limit": 100}).json()
chk("wallets after bulk = 5", w["total"] == 5, str(w["total"]))
b = [x for x in w["items"] if x["source"] == "seed_import"]
chk("bulk wallets label/source", len(b) == 3 and all(x["label"].startswith("Conta ") for x in b))

# portfolio
r = req("GET", "/portfolio")
chk("portfolio", r.status_code == 200 and r.json()["total_wallets"] == 5, r.text[:300])

# 10
r = req("POST", "/wallets/rescan")
chk("rescan 202", r.status_code == 202 and r.json()["queued"] == 5, r.text)
rj = r.json()
for _ in range(60):
    job = req("GET", f"/import-jobs/{rj['job_id']}").json()
    if job["status"] != "running":
        break
    time.sleep(3)
print("  rescan job", job)
chk("rescan done", job["status"] == "done" and job["processed"] == 5, str(job))

# 11
r = req("DELETE", "/wallets")
chk("clear all", r.status_code == 200 and r.json()["deleted"] == 5, r.text)
r = req("GET", "/wallets")
chk("empty after clear", r.json()["total"] == 0)
r = req("POST", "/wallets/rescan")
chk("rescan empty 422", r.status_code == 422, r.text)
r = req("DELETE", "/wallets")
chk("clear empty ok", r.status_code == 200 and r.json()["deleted"] == 0)

f = [n for n, ok in res if not ok]
print(f"\n{len(res)-len(f)}/{len(res)} passed. FAILED: {f}")
sys.exit(1 if f else 0)
