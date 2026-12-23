import asyncio
from contextlib import suppress
from fastapi import FastAPI, APIRouter, Query
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import DuplicateKeyError
from pymongo import ASCENDING, DESCENDING, IndexModel
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict
from typing import List, Optional
from fastapi import HTTPException
import alchemy
from alchemy import AlchemyError
import uuid
import secrets as secrets_lib
import bcrypt
from fastapi import Header
from fastapi.responses import Response
import csv, io
import hmac
import time
from fastapi.responses import JSONResponse
from starlette.requests import Request
from datetime import datetime, timezone, timedelta


ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# One entry per collection: every field a route filters, sorts or dedupes on. Add the index in the same edit as the query.
INDEXES: dict[str, list[IndexModel]] = {
    "wallets": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("created_at", ASCENDING)], name="created_at"),
        IndexModel([("address_key", ASCENDING)], name="address_key", unique=True),
        IndexModel([("balance_usd", DESCENDING), ("id", ASCENDING)], name="balance_desc_id"),
    ],
    "asset_cache": [
        IndexModel([("wallet_id", ASCENDING)], name="wallet_id", unique=True),
    ],
    "import_jobs": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
    ],
    "status_checks": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("timestamp", DESCENDING)], name="timestamp_desc"),
    ],
    "app_settings": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
    ],
}


async def ensure_indexes() -> None:
    for collection, models in INDEXES.items():
        for model in models:  # one at a time so a bad spec skips only itself
            try:
                await db[collection].create_indexes([model])
            except Exception as exc:  # never block boot on an index; the log line names what to fix
                logging.getLogger(__name__).error("ensure_indexes(%s.%s): %s", collection, model.document["name"], exc)

# Create the main app without a prefix
app = FastAPI()

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")


# Define Models
class StatusCheck(BaseModel):
    model_config = ConfigDict(extra="ignore")  # Ignore MongoDB's _id field
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    client_name: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class StatusCheckCreate(BaseModel):
    client_name: str

# Add your routes to the router instead of directly to app
@api_router.get("/")
async def root():
    return {"message": "Hello World"}

@api_router.post("/status", response_model=StatusCheck)
async def create_status_check(input: StatusCheckCreate):
    status_dict = input.model_dump()
    status_obj = StatusCheck(**status_dict)
    
    # Convert to dict and serialize datetime to ISO string for MongoDB
    doc = status_obj.model_dump()
    doc['timestamp'] = doc['timestamp'].isoformat()
    
    _ = await db.status_checks.insert_one(doc)
    return status_obj

@api_router.get("/status", response_model=List[StatusCheck])
async def get_status_checks(limit: int = Query(20, ge=1, le=100)):
    # Exclude MongoDB's _id field from the query results
    status_checks = await db.status_checks.find({}, {"_id": 0}).sort("timestamp", -1).limit(limit).to_list(limit)
    
    # Convert ISO string timestamps back to datetime objects
    for check in status_checks:
        if isinstance(check['timestamp'], str):
            check['timestamp'] = datetime.fromisoformat(check['timestamp'])
    
    return status_checks


CACHE_TTL_SECONDS = 300
EVM_NETWORKS = [k for k, v in alchemy.NETWORKS.items() if v["type"] == "evm"]
SOLANA_NETWORKS = [k for k, v in alchemy.NETWORKS.items() if v["type"] == "solana"]
TRON_NETWORKS = [k for k, v in alchemy.NETWORKS.items() if v["type"] == "tron"]
BITCOIN_NETWORKS = [k for k, v in alchemy.NETWORKS.items() if v["type"] == "bitcoin"]
NETWORKS_BY_CHAIN_TYPE = {"evm": EVM_NETWORKS, "solana": SOLANA_NETWORKS, "tron": TRON_NETWORKS, "bitcoin": BITCOIN_NETWORKS}
MAX_BULK_IMPORT = 8000
SETTINGS_ID = "app_settings"
SETTINGS_SESSION_TTL_MINUTES = 120


class SettingsPasswordCreate(BaseModel):
    password: str = Field(min_length=4, max_length=100)


class SettingsLoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=100)


class SettingsPasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=100)
    new_password: str = Field(min_length=4, max_length=100)


class AlchemyKeyIn(BaseModel):
    api_key: str = Field(min_length=10, max_length=200)


async def _get_settings_doc() -> dict:
    doc = await db.app_settings.find_one({"id": SETTINGS_ID}, {"_id": 0})
    return doc or {"id": SETTINGS_ID, "password_hash": None, "session_token": None, "session_expires_at": None, "alchemy_api_key": None}


async def _require_settings_session(x_settings_token: Optional[str]) -> None:
    doc = await _get_settings_doc()
    if not doc.get("password_hash"):
        raise HTTPException(401, "Defina uma senha de configurações primeiro.")
    if not x_settings_token or x_settings_token != doc.get("session_token"):
        raise HTTPException(401, "Sessão inválida. Faça login novamente.")
    expires = doc.get("session_expires_at")
    if not expires or datetime.now(timezone.utc) > datetime.fromisoformat(expires):
        raise HTTPException(401, "Sessão expirada. Faça login novamente.")


async def _load_alchemy_override() -> None:
    doc = await db.app_settings.find_one({"id": SETTINGS_ID}, {"_id": 0, "alchemy_api_key": 1})
    if doc and doc.get("alchemy_api_key"):
        os.environ["ALCHEMY_API_KEY"] = doc["alchemy_api_key"]


class WalletIn(BaseModel):
    label: str = Field(min_length=1, max_length=60, pattern=r"\S")
    address: str = Field(min_length=1, max_length=100)
    networks: List[str] = Field(min_length=1, max_length=30)


class WalletUpdate(BaseModel):
    label: Optional[str] = Field(default=None, min_length=1, max_length=60, pattern=r"\S")
    networks: Optional[List[str]] = Field(default=None, min_length=1, max_length=30)


class BulkWalletItem(BaseModel):
    address: str
    derivation_index: int = Field(ge=0)
    label: Optional[str] = Field(default=None, max_length=60)
    chain_type: str = Field(default="evm")


class BulkImportIn(BaseModel):
    addresses: List[BulkWalletItem] = Field(min_length=1, max_length=MAX_BULK_IMPORT)


def _validate_networks(chain_type: str, networks: List[str]) -> List[str]:
    nets = list(dict.fromkeys(networks))
    for n in nets:
        info = alchemy.NETWORKS.get(n)
        if not info or info["type"] != chain_type:
            raise HTTPException(422, f"Rede '{n}' não é compatível com este endereço.")
    return nets


async def _get_wallet(wallet_id: str) -> dict:
    w = await db.wallets.find_one({"id": wallet_id}, {"_id": 0, "address_key": 0})
    if not w:
        raise HTTPException(404, "Carteira não encontrada.")
    return w


async def _assets_for(wallet: dict, refresh: bool = False) -> dict:
    now = datetime.now(timezone.utc)
    if not refresh:
        c = await db.asset_cache.find_one({"wallet_id": wallet["id"]}, {"_id": 0})
        if c:
            age = (now - datetime.fromisoformat(c["fetched_at"])).total_seconds()
            if age < CACHE_TTL_SECONDS:
                return {**c["payload"], "fetched_at": c["fetched_at"], "cached": True}
    if wallet["chain_type"] == "tron":
        payload = await alchemy.fetch_tron_balance(wallet["address"])
    elif wallet["chain_type"] == "bitcoin":
        payload = await alchemy.fetch_bitcoin_balance(wallet["address"])
    else:
        payload = await alchemy.fetch_assets(wallet["address"], wallet["networks"])
    payload["total_usd"] = round(sum(t["value_usd"] or 0 for t in payload["tokens"]), 2)
    payload["unpriced_count"] = sum(1 for t in payload["tokens"] if t["value_usd"] is None)
    fetched_at = now.isoformat()
    await db.asset_cache.update_one(
        {"wallet_id": wallet["id"]},
        {"$set": {"wallet_id": wallet["id"], "fetched_at": fetched_at, "payload": payload}},
        upsert=True,
    )
    await db.wallets.update_one(
        {"id": wallet["id"]},
        {"$set": {"balance_usd": payload["total_usd"], "balance_checked_at": fetched_at, "balance_error": None}},
    )
    return {**payload, "fetched_at": fetched_at, "cached": False}


_job_pause_events: dict[str, asyncio.Event] = {}


async def _run_scan_job(job_id: str, wallets: List[dict]) -> None:
    by_addr = {w["address"]: w for w in wallets}
    evm_sol_items = [{"address": w["address"], "networks": w["networks"]} for w in wallets if w["chain_type"] in ("evm", "solana")]
    tron_addrs = [w["address"] for w in wallets if w["chain_type"] == "tron"]
    btc_addrs = [w["address"] for w in wallets if w["chain_type"] == "bitcoin"]
    state = {"processed": 0, "with_balance": 0}
    pause_event = asyncio.Event()
    pause_event.set()
    _job_pause_events[job_id] = pause_event

    async def on_chunk(result: dict):
        now_iso = datetime.now(timezone.utc).isoformat()
        for addr, r in result.items():
            w = by_addr[addr]
            if r.get("error"):
                await db.wallets.update_one({"id": w["id"]}, {"$set": {"balance_checked_at": now_iso, "balance_error": r["error"]}})
            else:
                total = round(sum(t["value_usd"] or 0 for t in r["tokens"]), 2)
                payload = {
                    "tokens": r["tokens"],
                    "partial_errors": r["partial_errors"],
                    "total_usd": total,
                    "unpriced_count": sum(1 for t in r["tokens"] if t["value_usd"] is None),
                }
                await db.asset_cache.update_one(
                    {"wallet_id": w["id"]},
                    {"$set": {"wallet_id": w["id"], "fetched_at": now_iso, "payload": payload}},
                    upsert=True,
                )
                await db.wallets.update_one({"id": w["id"]}, {"$set": {"balance_usd": total, "balance_checked_at": now_iso, "balance_error": None}})
                if total > 0:
                    state["with_balance"] += 1
            state["processed"] += 1
        await db.import_jobs.update_one({"id": job_id}, {"$set": {"processed": state["processed"], "with_balance": state["with_balance"]}})

    async def on_single(addr, res):
        await on_chunk({addr: res})

    tasks = []
    if evm_sol_items:
        tasks.append(alchemy.fetch_assets_bulk(evm_sol_items, on_chunk=on_chunk, pause_event=pause_event))
    if tron_addrs:
        tasks.append(alchemy.fetch_tron_balances_bulk(tron_addrs, on_single, pause_event=pause_event))
    if btc_addrs:
        tasks.append(alchemy.fetch_bitcoin_balances_bulk(btc_addrs, on_single, pause_event=pause_event))
    try:
        if tasks:
            await asyncio.gather(*tasks)
        await db.import_jobs.update_one({"id": job_id}, {"$set": {"status": "done"}})
    except Exception:
        logger.exception("scan job %s failed", job_id)
        await db.import_jobs.update_one({"id": job_id}, {"$set": {"status": "error"}})
    finally:
        _job_pause_events.pop(job_id, None)


@api_router.get("/networks")
async def list_networks():
    return [{"id": k, "name": v["name"], "type": v["type"]} for k, v in alchemy.NETWORKS.items()]


@api_router.get("/wallets")
async def list_wallets(skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500), sort: str = "balance_desc", balance: str = "all"):
    query = {}
    if balance == "funded":
        query["balance_usd"] = {"$gt": 0}
    elif balance == "zero":
        query["balance_usd"] = {"$lte": 0}
    total = await db.wallets.count_documents(query)
    sort_spec = [("balance_usd", DESCENDING), ("id", ASCENDING)] if sort == "balance_desc" else [("created_at", ASCENDING), ("id", ASCENDING)]
    items = await db.wallets.find(query, {"_id": 0, "address_key": 0}).sort(sort_spec).skip(skip).limit(limit).to_list(limit)
    return {"items": items, "total": total}


@api_router.get("/wallets/export.csv")
async def export_wallets_csv(balance: str = "funded"):
    query = {"balance_usd": {"$gt": 0}} if balance == "funded" else {}
    items = await db.wallets.find(query, {"_id": 0}).sort([("balance_usd", DESCENDING), ("id", ASCENDING)]).to_list(None)

    def safe(v):
        v = "" if v is None else str(v)
        return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["nome", "endereco", "tipo", "origem", "indice_derivacao", "saldo_usd", "verificado_em"])
    for it in items:
        w.writerow([safe(it.get("label")), it.get("address", ""), it.get("chain_type", ""), it.get("source", ""),
                    it.get("derivation_index", ""), f"{float(it.get('balance_usd') or 0):.2f}", it.get("balance_checked_at") or ""])
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="carteiras-{stamp}.csv"'})


@api_router.post("/wallets/bulk-import", status_code=202)
async def bulk_import_wallets(body: BulkImportIn):
    seen, to_insert, duplicates, invalid = set(), [], 0, 0
    now_iso = datetime.now(timezone.utc).isoformat()
    for item in body.addresses:
        addr = item.address.strip()
        chain_type = alchemy.detect_chain_type(addr)
        if chain_type is None or chain_type != item.chain_type:
            invalid += 1
            continue
        key = addr.lower() if chain_type == "evm" else addr
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        to_insert.append({
            "id": str(uuid.uuid4()),
            "label": (item.label or "").strip() or f"Conta {item.derivation_index}",
            "address": addr,
            "address_key": key,
            "chain_type": chain_type,
            "networks": NETWORKS_BY_CHAIN_TYPE[chain_type],
            "source": "seed_import",
            "derivation_index": item.derivation_index,
            "balance_usd": 0.0,
            "balance_checked_at": None,
            "balance_error": None,
            "created_at": now_iso,
        })
    existing_keys = set()
    if to_insert:
        cursor = db.wallets.find({"address_key": {"$in": [d["address_key"] for d in to_insert]}}, {"address_key": 1})
        existing_keys = {d["address_key"] async for d in cursor}
    fresh = [d for d in to_insert if d["address_key"] not in existing_keys]
    duplicates += len(to_insert) - len(fresh)
    if not fresh and not to_insert:
        raise HTTPException(422, "Nenhum endereço válido para importar.")
    if fresh:
        await db.wallets.insert_many([dict(d) for d in fresh])
    job_id = str(uuid.uuid4())
    await db.import_jobs.insert_one({
        "id": job_id,
        "total": len(fresh),
        "processed": 0,
        "with_balance": 0,
        "duplicates": duplicates,
        "invalid": invalid,
        "status": "running" if fresh else "done",
        "paused": False,
        "created_at": now_iso,
    })
    if fresh:
        for d in fresh:
            d.pop("address_key", None)
        asyncio.create_task(_run_scan_job(job_id, fresh))
    return {"job_id": job_id, "queued": len(fresh), "duplicates": duplicates, "invalid": invalid}


@api_router.get("/import-jobs/{job_id}")
async def get_import_job(job_id: str):
    job = await db.import_jobs.find_one({"id": job_id}, {"_id": 0})
    if not job:
        raise HTTPException(404, "Importação não encontrada.")
    return job


@api_router.post("/import-jobs/{job_id}/pause")
async def pause_import_job(job_id: str):
    event = _job_pause_events.get(job_id)
    if event is None:
        raise HTTPException(404, "Importação não encontrada ou já concluída.")
    event.clear()
    await db.import_jobs.update_one({"id": job_id}, {"$set": {"paused": True}})
    return await db.import_jobs.find_one({"id": job_id}, {"_id": 0})


@api_router.post("/import-jobs/{job_id}/resume")
async def resume_import_job(job_id: str):
    event = _job_pause_events.get(job_id)
    if event is None:
        raise HTTPException(404, "Importação não encontrada ou já concluída.")
    event.set()
    await db.import_jobs.update_one({"id": job_id}, {"$set": {"paused": False}})
    return await db.import_jobs.find_one({"id": job_id}, {"_id": 0})


@api_router.post("/wallets/rescan", status_code=202)
async def rescan_wallets():
    wallets = await db.wallets.find({}, {"_id": 0, "address_key": 0}).to_list(length=None)
    if not wallets:
        raise HTTPException(422, "Nenhuma carteira cadastrada.")
    job_id = str(uuid.uuid4())
    await db.import_jobs.insert_one({
        "id": job_id, "total": len(wallets), "processed": 0, "with_balance": 0,
        "duplicates": 0, "invalid": 0, "status": "running", "paused": False, "created_at": datetime.now(timezone.utc).isoformat(),
    })
    asyncio.create_task(_run_scan_job(job_id, wallets))
    return {"job_id": job_id, "queued": len(wallets)}


@api_router.delete("/wallets", status_code=200)
async def clear_wallets():
    res = await db.wallets.delete_many({})
    await db.asset_cache.delete_many({})
    await db.import_jobs.delete_many({})
    return {"deleted": res.deleted_count}


@api_router.post("/wallets", status_code=201)
async def create_wallet(body: WalletIn):
    address = body.address.strip()
    chain_type = alchemy.detect_chain_type(address)
    if not chain_type:
        raise HTTPException(422, "Endereço não reconhecido. Formatos aceitos: EVM (0x…), Solana, TRON (T…) e Bitcoin (1…, 3… ou bc1…).")
    networks = _validate_networks(chain_type, body.networks)
    key = address.lower() if chain_type == "evm" else address
    if await db.wallets.find_one({"address_key": key}):
        raise HTTPException(409, "Esta carteira já está cadastrada.")
    doc = {
        "id": str(uuid.uuid4()),
        "label": body.label.strip(),
        "address": address,
        "address_key": key,
        "chain_type": chain_type,
        "networks": networks,
        "source": "manual",
        "derivation_index": None,
        "balance_usd": 0.0,
        "balance_checked_at": None,
        "balance_error": None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        await db.wallets.insert_one(dict(doc))
    except DuplicateKeyError:
        raise HTTPException(409, "Esta carteira já está cadastrada.")
    doc.pop("address_key")
    return doc


@api_router.patch("/wallets/{wallet_id}")
async def update_wallet(wallet_id: str, body: WalletUpdate):
    w = await _get_wallet(wallet_id)
    upd = {}
    if body.label is not None:
        upd["label"] = body.label.strip()
    if body.networks is not None:
        upd["networks"] = _validate_networks(w["chain_type"], body.networks)
        await db.asset_cache.delete_one({"wallet_id": wallet_id})
    if upd:
        await db.wallets.update_one({"id": wallet_id}, {"$set": upd})
    return await _get_wallet(wallet_id)


@api_router.delete("/wallets/{wallet_id}", status_code=204)
async def delete_wallet(wallet_id: str):
    res = await db.wallets.delete_one({"id": wallet_id})
    if not res.deleted_count:
        raise HTTPException(404, "Carteira não encontrada.")
    await db.asset_cache.delete_one({"wallet_id": wallet_id})


@api_router.get("/wallets/{wallet_id}")
async def get_wallet(wallet_id: str):
    return await _get_wallet(wallet_id)


@api_router.get("/wallets/{wallet_id}/assets")
async def wallet_assets(wallet_id: str, refresh: bool = False):
    w = await _get_wallet(wallet_id)
    try:
        return await _assets_for(w, refresh)
    except AlchemyError as e:
        raise HTTPException(e.status, e.message)


@api_router.get("/wallets/{wallet_id}/transfers")
async def wallet_transfers(wallet_id: str, page_key: Optional[str] = None, limit: int = Query(25, ge=1, le=100), networks: Optional[str] = None):
    w = await _get_wallet(wallet_id)
    try:
        if w["chain_type"] == "evm":
            nets = [n for n in (networks.split(",") if networks else w["networks"]) if n in w["networks"]]
            if not nets:
                raise HTTPException(422, "Selecione ao menos uma rede da carteira.")
            if len(nets) > 5:
                raise HTTPException(422, "A Alchemy aceita no máximo 5 redes por consulta de histórico.")
            return await alchemy.fetch_evm_transfers(w["address"], nets, page_key, limit)
        if w["chain_type"] == "solana":
            return await alchemy.fetch_solana_signatures(w["address"], page_key, limit)
        return {"transfers": [], "partial_errors": [], "next_page": None, "unsupported": True}
    except AlchemyError as e:
        raise HTTPException(e.status, e.message)


@api_router.get("/portfolio")
async def portfolio():
    total_usd = 0.0
    agg = await db.wallets.aggregate([{"$group": {"_id": None, "total": {"$sum": "$balance_usd"}}}]).to_list(1)
    if agg:
        total_usd = round(agg[0]["total"], 2)
    total_wallets = await db.wallets.count_documents({})
    with_balance = await db.wallets.count_documents({"balance_usd": {"$gt": 0}})
    pending = await db.wallets.count_documents({"balance_checked_at": None})
    top_wallets = await db.wallets.find({}, {"_id": 0, "address_key": 0}).sort("balance_usd", DESCENDING).limit(12).to_list(12)
    top_ids = [w["id"] for w in top_wallets if w["balance_usd"] > 0][:200]
    caches = await db.asset_cache.find({"wallet_id": {"$in": top_ids}}, {"_id": 0}).to_list(len(top_ids)) if top_ids else []
    label_by_id = {w["id"]: w["label"] for w in top_wallets}
    by_network: dict[str, float] = {}
    holdings = []
    oldest_fetch = None
    for c in caches:
        if oldest_fetch is None or c["fetched_at"] < oldest_fetch:
            oldest_fetch = c["fetched_at"]
        for t in c["payload"].get("tokens", []):
            if t["value_usd"] is not None:
                by_network[t["network"]] = by_network.get(t["network"], 0) + t["value_usd"]
                holdings.append({**t, "wallet_id": c["wallet_id"], "wallet_label": label_by_id.get(c["wallet_id"], "")})
    holdings.sort(key=lambda x: x["value_usd"], reverse=True)
    rows = [{
        "wallet": w,
        "total_usd": w["balance_usd"],
        "error": w.get("balance_error"),
    } for w in top_wallets]
    return {
        "total_usd": total_usd,
        "total_wallets": total_wallets,
        "with_balance": with_balance,
        "pending": pending,
        "wallets": rows,
        "by_network": sorted(
            [{"network": k, "name": alchemy.NETWORKS.get(k, {}).get("name", k), "value_usd": round(v, 2)} for k, v in by_network.items()],
            key=lambda x: x["value_usd"], reverse=True,
        ),
        "top_holdings": holdings[:15],
        "oldest_fetch": oldest_fetch,
    }


@api_router.get("/settings/status")
async def settings_status():
    doc = await _get_settings_doc()
    return {"password_set": bool(doc.get("password_hash"))}


@api_router.post("/settings/password", status_code=201)
async def create_settings_password(body: SettingsPasswordCreate):
    doc = await _get_settings_doc()
    if doc.get("password_hash"):
        raise HTTPException(409, "Senha já configurada. Use a troca de senha.")
    password_hash = bcrypt.hashpw(body.password.encode(), bcrypt.gensalt()).decode()
    await db.app_settings.update_one({"id": SETTINGS_ID}, {"$set": {"id": SETTINGS_ID, "password_hash": password_hash}}, upsert=True)
    return {"password_set": True}


@api_router.post("/settings/login")
async def settings_login(body: SettingsLoginIn):
    doc = await _get_settings_doc()
    if not doc.get("password_hash") or not bcrypt.checkpw(body.password.encode(), doc["password_hash"].encode()):
        raise HTTPException(401, "Senha incorreta.")
    token = secrets_lib.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(minutes=SETTINGS_SESSION_TTL_MINUTES)).isoformat()
    await db.app_settings.update_one({"id": SETTINGS_ID}, {"$set": {"session_token": token, "session_expires_at": expires}})
    return {"token": token, "expires_at": expires}


@api_router.post("/settings/logout")
async def settings_logout(x_settings_token: Optional[str] = Header(default=None)):
    await db.app_settings.update_one({"id": SETTINGS_ID}, {"$set": {"session_token": None, "session_expires_at": None}})
    return {"ok": True}


@api_router.post("/settings/change-password")
async def change_settings_password(body: SettingsPasswordChange, x_settings_token: Optional[str] = Header(default=None)):
    await _require_settings_session(x_settings_token)
    doc = await _get_settings_doc()
    if not bcrypt.checkpw(body.current_password.encode(), doc["password_hash"].encode()):
        raise HTTPException(401, "Senha atual incorreta.")
    new_hash = bcrypt.hashpw(body.new_password.encode(), bcrypt.gensalt()).decode()
    await db.app_settings.update_one({"id": SETTINGS_ID}, {"$set": {"password_hash": new_hash, "session_token": None, "session_expires_at": None}})
    return {"ok": True}


@api_router.get("/settings/alchemy-key")
async def get_alchemy_key_status(x_settings_token: Optional[str] = Header(default=None)):
    await _require_settings_session(x_settings_token)
    doc = await _get_settings_doc()
    custom = doc.get("alchemy_api_key")
    current = custom or os.environ.get("ALCHEMY_API_KEY", "")
    preview = f"••••{current[-4:]}" if current else None
    return {"configured": bool(current), "preview": preview, "custom": bool(custom)}


@api_router.put("/settings/alchemy-key")
async def set_alchemy_key(body: AlchemyKeyIn, x_settings_token: Optional[str] = Header(default=None)):
    await _require_settings_session(x_settings_token)
    api_key = body.api_key.strip()
    try:
        await alchemy.test_api_key(api_key)
    except AlchemyError as e:
        raise HTTPException(422, f"Chave inválida: {e.message}")
    await db.app_settings.update_one(
        {"id": SETTINGS_ID},
        {"$set": {"alchemy_api_key": api_key, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    os.environ["ALCHEMY_API_KEY"] = api_key
    return {"configured": True, "preview": f"••••{api_key[-4:]}"}


APP_SESSION_TTL_HOURS = 24 * 7
LOGIN_MAX_FAILS = 8
LOGIN_LOCK_SECONDS = 60
_login_fails: dict = {}
PUBLIC_API_PATHS = {"/api/", "/api/auth/login"}


class AppLoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


def _bearer(request: Request) -> Optional[str]:
    h = request.headers.get("authorization", "")
    return h[7:].strip() if h.lower().startswith("bearer ") else None


async def _valid_app_session(token: Optional[str]) -> bool:
    if not token:
        return False
    doc = await db.app_sessions.find_one({"token": token}, {"_id": 0, "expires_at": 1})
    return bool(doc and datetime.now(timezone.utc) < datetime.fromisoformat(doc["expires_at"]))


@app.middleware("http")
async def require_app_login(request: Request, call_next):
    path = request.url.path
    if request.method == "OPTIONS" or not path.startswith("/api") or path in PUBLIC_API_PATHS:
        return await call_next(request)
    if not await _valid_app_session(_bearer(request)):
        return JSONResponse({"detail": "Faça login para continuar."}, status_code=401)
    return await call_next(request)


@api_router.post("/auth/login")
async def app_login(body: AppLoginIn, request: Request):
    user, pwd = os.environ.get("APP_LOGIN_USER"), os.environ.get("APP_LOGIN_PASSWORD")
    if not user or not pwd:
        raise HTTPException(503, "Login do app não configurado.")
    ip = "*"
    fails, until = _login_fails.get(ip, (0, 0.0))
    if until > time.time():
        raise HTTPException(429, "Muitas tentativas. Aguarde um minuto e tente de novo.")
    ok = hmac.compare_digest(body.username.strip().lower().encode(), user.strip().lower().encode()) & hmac.compare_digest(body.password.encode(), pwd.encode())
    if not ok:
        fails += 1
        _login_fails[ip] = (0, time.time() + LOGIN_LOCK_SECONDS) if fails >= LOGIN_MAX_FAILS else (fails, 0.0)
        raise HTTPException(401, "Usuário ou senha incorretos.")
    _login_fails.pop(ip, None)
    token = secrets_lib.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    await db.app_sessions.delete_many({"expires_at": {"$lt": now.isoformat()}})
    await db.app_sessions.insert_one({"token": token, "expires_at": (now + timedelta(hours=APP_SESSION_TTL_HOURS)).isoformat()})
    return {"token": token}


@api_router.get("/auth/me")
async def app_me():
    return {"ok": True}


@api_router.post("/auth/logout")
async def app_logout(request: Request):
    token = _bearer(request)
    if token:
        await db.app_sessions.delete_one({"token": token})
    return {"ok": True}


# Include the router in the main app
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

@app.on_event("startup")
async def start_index_build():
    app.state.index_task = asyncio.create_task(ensure_indexes())  # background: a big index build must not block boot
    await _load_alchemy_override()
    # jobs left "running" from before a restart have no task behind them anymore
    await db.import_jobs.update_many({"status": "running"}, {"$set": {"status": "error"}})

@app.on_event("shutdown")
async def shutdown_db_client():
    app.state.index_task.cancel()  # stop a build still running before its client closes
    with suppress(asyncio.CancelledError):
        await app.state.index_task
    client.close()