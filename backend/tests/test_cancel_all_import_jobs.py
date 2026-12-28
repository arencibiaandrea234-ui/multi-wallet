# Verifies POST /api/import-jobs/cancel-all:
#   - returns {"cancelled": N} for the caller's running jobs
#   - 401 without a token
#   - never touches another owner_id's running job (owner isolation)
# Uses an in-process ASGI client against a throwaway DB (no real data touched). Alchemy is mocked to
# hold jobs "running" (release held open) so cancel-all has live jobs to cancel.
import asyncio
import os
import sys
import uuid
from pathlib import Path

DB = f"test_cancelall_{uuid.uuid4().hex[:8]}"
os.environ["DB_NAME"] = DB
os.environ.setdefault("MONGO_URL", "mongodb://localhost:27017")
os.environ["APP_LOGIN_USER"] = "cancelall_admin"
os.environ["APP_LOGIN_PASSWORD"] = "cancelall-test-pass"
os.environ["ALCHEMY_API_KEY"] = "env-admin-key-cancelall"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx  # noqa: E402
import server  # noqa: E402
import alchemy  # noqa: E402

release = asyncio.Event()


def evm(i):
    return "0x" + f"{i:040x}"


async def held_bulk(items, api_key, on_chunk=None, concurrency=10, pause_event=None, cancel_event=None):
    # Keeps each job "running" until the test lets go (release) or it is cancelled.
    for it in items:
        if cancel_event is not None and cancel_event.is_set():
            continue
        await release.wait()
        await on_chunk({it["address"]: {"tokens": [], "partial_errors": []}})


async def _run():
    alchemy.fetch_assets_bulk = held_bulk
    db = server.db
    await server.start_index_build()
    await asyncio.sleep(1)

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=server.app), base_url="http://t") as c:
        # ---- 401 without token ----
        r = await c.post("/api/import-jobs/cancel-all")
        assert r.status_code == 401, r.text

        r = await c.post("/api/auth/login", json={"username": "cancelall_admin", "password": "cancelall-test-pass"})
        h = {"Authorization": f"Bearer {r.json()['token']}"}

        # ---- create two running jobs for the caller (admin) ----
        for base in (1, 100):
            body = {"addresses": [{"address": evm(base + i), "derivation_index": base + i, "chain_type": "evm"} for i in range(5)]}
            rr = await c.post("/api/wallets/bulk-import", json=body, headers=h)
            assert rr.status_code == 202, rr.text
        await asyncio.sleep(0.4)
        caller_running = await db.import_jobs.count_documents({"owner_id": "admin", "status": "running"})
        assert caller_running == 2, f"expected 2 running caller jobs, got {caller_running}"

        # ---- fictitious running job owned by a DIFFERENT owner_id ----
        other_job_id = str(uuid.uuid4())
        await db.import_jobs.insert_one({
            "id": other_job_id, "owner_id": "someone-else", "total": 10, "processed": 0,
            "with_balance": 0, "duplicates": 0, "invalid": 0, "status": "running",
            "waiting": True, "paused": False, "created_at": "2024-01-01T00:00:00+00:00",
        })

        # ---- cancel-all ----
        r = await c.post("/api/import-jobs/cancel-all", headers=h)
        assert r.status_code == 200, r.text
        assert r.json() == {"cancelled": 2}, r.json()

        # caller's jobs are now cancelled
        assert await db.import_jobs.count_documents({"owner_id": "admin", "status": "running"}) == 0
        assert await db.import_jobs.count_documents({"owner_id": "admin", "status": "cancelled"}) == 2

        # the other owner's job is untouched
        other = await db.import_jobs.find_one({"id": other_job_id}, {"_id": 0, "status": 1})
        assert other["status"] == "running", f"cancel-all touched another owner: {other}"

        # ---- second cancel-all now finds nothing running ----
        r = await c.post("/api/import-jobs/cancel-all", headers=h)
        assert r.json() == {"cancelled": 0}, r.json()

        release.set()
        await asyncio.sleep(0.3)
        # cancelled mid-flight: no wallets written
        assert await db.wallets.count_documents({}) == 0

    await server.client.drop_database(DB)


def test_cancel_all_import_jobs():
    asyncio.run(_run())
