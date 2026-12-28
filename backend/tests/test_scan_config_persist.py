# In-process test (throwaway Mongo DB): GET/PUT /api/settings/scan-config persistence, range validation,
# settings-session gating, and per-user isolation of scan_concurrency. No real data touched.
import asyncio
import os
import sys
import uuid
from pathlib import Path

DB = f"test_scancfg_{uuid.uuid4().hex[:8]}"
os.environ["DB_NAME"] = DB
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ["APP_LOGIN_USER"] = "donas"
os.environ["APP_LOGIN_PASSWORD"] = "donas-test-pass"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import server  # noqa: E402


async def _run():
    await server.start_index_build()
    await asyncio.sleep(1)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://t") as c:
        async def login(u, p):
            r = await c.post("/api/auth/login", json={"username": u, "password": p})
            assert r.status_code == 200, r.text
            return {"Authorization": f"Bearer {r.json()['token']}"}

        donas = await login("donas", "donas-test-pass")
        btc = await login("bitcoin", "Ads102030@@")

        # scan-config is gated behind a settings password
        r = await c.get("/api/settings/scan-config", headers=donas)
        assert r.status_code == 401, r.text

        # create settings password + session for donas
        assert (await c.post("/api/settings/password", json={"password": "cfg-pass"}, headers=donas)).status_code == 201
        tok = (await c.post("/api/settings/login", json={"password": "cfg-pass"}, headers=donas)).json()["token"]
        sh = {**donas, "x-settings-token": tok}

        # default is 5
        r = await c.get("/api/settings/scan-config", headers=sh)
        assert r.status_code == 200, r.text
        assert r.json()["concurrency"] == 5 and r.json()["default"] == 5, r.json()

        # PUT 8 persists (GET after PUT)
        r = await c.put("/api/settings/scan-config", json={"concurrency": 8}, headers=sh)
        assert r.status_code == 200 and r.json()["concurrency"] == 8, r.text
        assert (await c.get("/api/settings/scan-config", headers=sh)).json()["concurrency"] == 8

        # range validation 1..10
        assert (await c.put("/api/settings/scan-config", json={"concurrency": 0}, headers=sh)).status_code == 422
        assert (await c.put("/api/settings/scan-config", json={"concurrency": 11}, headers=sh)).status_code == 422
        # unchanged after invalid attempts
        assert (await c.get("/api/settings/scan-config", headers=sh)).json()["concurrency"] == 8

        # bad settings token rejected
        assert (await c.get("/api/settings/scan-config", headers={**donas, "x-settings-token": "nope"})).status_code == 401

        # per-user isolation: bitcoin's scan-config is independent of donas'
        assert (await c.get("/api/settings/scan-config", headers=btc)).status_code == 401  # bitcoin has no settings pw
        assert (await c.post("/api/settings/password", json={"password": "btc-cfg"}, headers=btc)).status_code == 201
        btok = (await c.post("/api/settings/login", json={"password": "btc-cfg"}, headers=btc)).json()["token"]
        bsh = {**btc, "x-settings-token": btok}
        assert (await c.get("/api/settings/scan-config", headers=bsh)).json()["concurrency"] == 5  # not affected by donas' 8


def test_scan_config_persist_and_isolation():
    asyncio.run(_run())
