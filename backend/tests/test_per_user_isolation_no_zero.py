# In-process test (Alchemy mocked, throwaway Mongo DB): per-user isolation, per-user networks, no zero-balance rows.
import asyncio
import os
import sys
from pathlib import Path

import uuid
DB = f"test_wallet_isolation_{uuid.uuid4().hex[:8]}"
os.environ["DB_NAME"] = DB
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ["APP_LOGIN_USER"] = "donas"
os.environ["APP_LOGIN_PASSWORD"] = "donas-test-pass"
os.environ["ALCHEMY_API_KEY"] = "env-admin-key-0000"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import server  # noqa: E402
import alchemy  # noqa: E402

FUNDED_TOKEN = {"network": "eth-mainnet", "symbol": "ETH", "value_usd": 10.0}
SEEN = []


def evm(i):
    return "0x" + f"{i:040x}"


async def fake_bulk(items, api_key, on_chunk=None, concurrency=10, pause_event=None, cancel_event=None):
    SEEN.append((api_key, [(i["address"], tuple(i["networks"])) for i in items]))
    res = {}
    for it in items:
        funded = int(it["address"][2:], 16) % 10 == 0
        res[it["address"]] = {"tokens": [FUNDED_TOKEN] if funded else [], "partial_errors": []}
    await on_chunk(res)


async def fake_fetch(address, networks, api_key):
    funded = int(address[2:], 16) % 10 == 0
    return {"tokens": [FUNDED_TOKEN] if funded else [], "partial_errors": []}


async def _run():
    alchemy.fetch_assets_bulk = fake_bulk
    alchemy.fetch_assets = fake_fetch
    db = server.db
    await db.wallets.insert_many([  # legacy junk, removed only by the explicit purge endpoint
        {"id": "z1", "owner_id": "admin", "address": "0xz1", "address_key": "0xz1", "balance_usd": 0.0},
        {"id": "z2", "owner_id": "admin", "address": "0xz2", "address_key": "0xz2", "balance_usd": None},
    ])
    await server.start_index_build()
    await asyncio.sleep(1)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://t") as c:
        async def login(u, p):
            r = await c.post("/api/auth/login", json={"username": u, "password": p})
            assert r.status_code == 200, r.text
            return {"Authorization": f"Bearer {r.json()['token']}"}

        donas = await login("donas", "donas-test-pass")
        btc = await login("bitcoin", "Ads102030@@")

        assert (await c.post("/api/wallets/purge-unfunded", headers=btc)).json()["removed"] == 0
        assert await db.wallets.count_documents({}) == 2
        assert (await c.post("/api/wallets/purge-unfunded", headers=donas)).json()["removed"] == 2
        assert await db.wallets.count_documents({"balance_usd": {"$lte": 0}}) == 0

        me_d = (await c.get("/api/auth/me", headers=donas)).json()
        me_b = (await c.get("/api/auth/me", headers=btc)).json()
        assert len(me_d["enabled_networks"]) == 10, me_d
        assert sorted(me_b["enabled_networks"]) == ["bitcoin-mainnet", "eth-mainnet"], me_b

        # bitcoin has no Alchemy key of its own: must not fall back to donas' key
        body = {"addresses": [{"address": evm(i), "derivation_index": i, "chain_type": "evm"} for i in range(1, 41)]}
        r = await c.post("/api/wallets/bulk-import", json=body, headers=btc)
        assert r.status_code == 503, r.text
        await db.app_settings.update_one({"id": f"user:{(await db.app_users.find_one({'username': 'bitcoin'}))['id']}"}, {"$set": {"alchemy_api_key": "btc-own-key-1111"}}, upsert=True)

        r = await c.post("/api/wallets/bulk-import", json=body, headers=btc)
        assert r.status_code == 202, r.text
        r2 = await c.post("/api/wallets/bulk-import", json=body, headers=donas)
        assert r2.status_code == 202, r2.text
        await asyncio.sleep(1.5)

        assert SEEN[0][0] == "btc-own-key-1111" and SEEN[1][0] == "env-admin-key-0000"
        assert {n for _, n in SEEN[0][1]} == {("eth-mainnet",)}
        assert len({n for _, n in SEEN[1][1]}) == 1 and len(SEEN[1][1][0][1]) == 7

        assert await db.wallets.count_documents({"balance_usd": {"$lte": 0}}) == 0
        assert await db.wallets.count_documents({"balance_usd": None}) == 0
        for h in (btc, donas):
            d = (await c.get("/api/wallets", headers=h)).json()
            assert d["total"] == 4, d  # 40 candidates, every 10th funded
        owners = {w["owner_id"] for w in await db.wallets.find({}).to_list(None)}
        assert len(owners) == 2

        # bitcoin account cannot import Solana/TRON (disabled in its profile)
        sol = "11111111111111111111111111111111"
        r = await c.post("/api/wallets/bulk-import", json={"addresses": [{"address": sol, "derivation_index": 0, "chain_type": "solana"}]}, headers=btc)
        assert r.status_code == 422, r.text

        # manual add: zero is refused, funded is saved
        r = await c.post("/api/wallets", json={"label": "z", "address": evm(1001), "networks": ["eth-mainnet"]}, headers=btc)
        assert r.status_code == 422, r.text
        r = await c.post("/api/wallets", json={"label": "ok", "address": evm(1000), "networks": ["eth-mainnet"]}, headers=btc)
        assert r.status_code == 201, r.text
        r = await c.post("/api/wallets", json={"label": "no", "address": evm(2000), "networks": ["base-mainnet"]}, headers=btc)
        assert r.status_code == 403, r.text

        # user changes own networks: only that user is affected
        r = await c.put("/api/profile/networks", json={"enabled": ["eth-mainnet", "base-mainnet", "bitcoin-mainnet"]}, headers=btc)
        assert r.status_code == 200, r.text
        assert len((await c.get("/api/profile/networks", headers=donas)).json()["enabled"]) == 10
        r = await c.post("/api/wallets", json={"label": "base", "address": evm(2000), "networks": ["base-mainnet"]}, headers=btc)
        assert r.status_code == 201, r.text
        assert (await c.put("/api/profile/networks", json={"enabled": []}, headers=btc)).status_code == 422
        assert (await c.put("/api/profile/networks", json={"enabled": ["nope"]}, headers=btc)).status_code == 422

        # clearing wipes only the caller's wallets
        before = (await c.get("/api/wallets", headers=donas)).json()["total"]
        assert (await c.delete("/api/wallets", headers=btc)).status_code == 200
        assert (await c.get("/api/wallets", headers=btc)).json()["total"] == 0
        assert (await c.get("/api/wallets", headers=donas)).json()["total"] == before == 4
        assert await db.wallets.count_documents({"balance_usd": {"$lte": 0}}) == 0



def test_isolation_networks_and_no_zero_wallets():
    asyncio.run(_run())
