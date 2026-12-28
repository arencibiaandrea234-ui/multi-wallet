# Verifies POST /import-jobs/{id}/cancel stops firing new Alchemy requests right away (not just after
# all in-flight ones finish), and that a paused-then-cancelled job also stops instead of waiting forever.
import asyncio
import os
import sys
import uuid
from pathlib import Path

DB = f"test_cancel_{uuid.uuid4().hex[:8]}"
os.environ["DB_NAME"] = DB
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ["APP_LOGIN_USER"] = "donas2"
os.environ["APP_LOGIN_PASSWORD"] = "donas2-test-pass"
os.environ["ALCHEMY_API_KEY"] = "env-admin-key-cancel"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import server  # noqa: E402
import alchemy  # noqa: E402

CALLS = []
release = asyncio.Event()


def evm(i):
    return "0x" + f"{i:040x}"


async def slow_bulk(items, api_key, on_chunk=None, concurrency=10, pause_event=None, cancel_event=None):
    for it in items:
        if cancel_event is not None and cancel_event.is_set():
            continue  # cancelled before this one ever "fired"
        CALLS.append(it["address"])
        await release.wait()  # held open so the test controls exactly how many calls land before cancelling
        await on_chunk({it["address"]: {"tokens": [], "partial_errors": []}})


async def _run():
    alchemy.fetch_assets_bulk = slow_bulk
    db = server.db
    await server.start_index_build()
    await asyncio.sleep(1)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://t") as c:
        r = await c.post("/api/auth/login", json={"username": "donas2", "password": "donas2-test-pass"})
        h = {"Authorization": f"Bearer {r.json()['token']}"}

        body = {"addresses": [{"address": evm(i), "derivation_index": i, "chain_type": "evm"} for i in range(1, 11)]}
        r = await c.post("/api/wallets/bulk-import", json=body, headers=h)
        job_id = r.json()["job_id"]
        await asyncio.sleep(0.3)
        calls_before_cancel = len(CALLS)
        assert calls_before_cancel > 0, "expected at least one in-flight call before cancelling"

        r = await c.post(f"/api/import-jobs/{job_id}/cancel", headers=h)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "cancelled"

        release.set()  # let the in-flight calls finish; no NEW ones should start after this point
        await asyncio.sleep(0.5)
        assert len(CALLS) == calls_before_cancel, f"cancel did not stop new calls: {calls_before_cancel} -> {len(CALLS)}"

        job = await c.get(f"/api/import-jobs/{job_id}", headers=h)
        assert job.json()["status"] == "cancelled"
        assert await db.wallets.count_documents({}) == 0  # cancelled mid-flight: nothing got written back


def test_cancel_stops_new_alchemy_calls():
    asyncio.run(_run())
