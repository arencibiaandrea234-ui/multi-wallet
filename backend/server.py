import asyncio
from contextlib import suppress
from fastapi import FastAPI, APIRouter, Query
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo.errors import DuplicateKeyError
from pymongo.errors import BulkWriteError
from pymongo import ASCENDING, DESCENDING, IndexModel, UpdateOne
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
        IndexModel([("owner_id", ASCENDING), ("address_key", ASCENDING)], name="owner_address_key", unique=True),
        IndexModel([("balance_usd", DESCENDING), ("id", ASCENDING)], name="balance_desc_id"),
        IndexModel([("owner_id", ASCENDING), ("balance_usd", DESCENDING), ("id", ASCENDING)], name="owner_balance_desc_id"),
        IndexModel([("owner_id", ASCENDING), ("balance_checked_at", ASCENDING)], name="owner_checked"),
        IndexModel([("owner_id", ASCENDING), ("created_at", ASCENDING), ("id", ASCENDING)], name="owner_created_id"),
    ],
    "app_sessions": [
        IndexModel([("token", ASCENDING)], name="token", unique=True),
    ],
    "asset_cache": [
        IndexModel([("wallet_id", ASCENDING)], name="wallet_id", unique=True),
    ],
    "import_jobs": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("owner_id", ASCENDING)], name="owner_id"),
        IndexModel([("status", ASCENDING), ("created_at", ASCENDING)], name="status_created"),
    ],
    "status_checks": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("timestamp", DESCENDING)], name="timestamp_desc"),
    ],
    "app_settings": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
    ],
    "app_users": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("username", ASCENDING)], name="username", unique=True),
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

ALL_NETWORK_IDS = list(alchemy.NETWORKS.keys())
# Defaults applied only when a profile has no saved choice yet; each user can change their own list later.
SECONDARY_USERS_SEED = [
    {"username": "bitcoin", "password": "Ads102030@@", "enabled_networks": ["eth-mainnet", "bitcoin-mainnet"]},
]
LEGACY_SCOPE_NETWORKS = {"btc_eth": ["eth-mainnet", "bitcoin-mainnet"], "full": ALL_NETWORK_IDS}


def user_networks(principal: dict, chain_type: str) -> List[str]:
    enabled = set(principal["enabled_networks"])
    return [n for n in NETWORKS_BY_CHAIN_TYPE[chain_type] if n in enabled]


def allowed_chain_types(principal: dict) -> set:
    return {t for t in NETWORKS_BY_CHAIN_TYPE if user_networks(principal, t)}


def _clean_networks(nets) -> List[str]:
    return [n for n in ALL_NETWORK_IDS if n in set(nets or [])]


async def _seed_users() -> None:
    admin_user = (os.environ.get("APP_LOGIN_USER") or "").strip().lower()
    if admin_user:
        await db.app_users.update_one(
            {"id": "admin"},
            {"$set": {"username": admin_user}, "$setOnInsert": {"id": "admin", "password_hash": None, "enabled_networks": ALL_NETWORK_IDS, "created_at": datetime.now(timezone.utc).isoformat()}},
            upsert=True,
        )
    for u in SECONDARY_USERS_SEED:
        if await db.app_users.find_one({"username": u["username"]}, {"_id": 1}):
            continue  # never overwrite: the owner may have changed the password or networks since
        await db.app_users.insert_one({
            "id": str(uuid.uuid4()),
            "username": u["username"],
            "password_hash": bcrypt.hashpw(u["password"].encode(), bcrypt.gensalt()).decode(),
            "enabled_networks": u["enabled_networks"],
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    # profiles created before per-user network lists existed: carry over what their old fixed scope allowed
    async for u in db.app_users.find({"enabled_networks": {"$exists": False}}, {"_id": 0, "id": 1, "network_scope": 1}):
        await db.app_users.update_one({"id": u["id"]}, {"$set": {"enabled_networks": LEGACY_SCOPE_NETWORKS.get(u.get("network_scope"), ALL_NETWORK_IDS)}})


_principal_cache: dict[str, tuple[float, dict]] = {}
PRINCIPAL_CACHE_SECONDS = 20


async def _resolve_principal(token: Optional[str]) -> Optional[dict]:
    if not token:
        return None
    hit = _principal_cache.get(token)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    principal = await _resolve_principal_uncached(token)
    if principal:
        if len(_principal_cache) > 2000:
            _principal_cache.clear()
        _principal_cache[token] = (time.monotonic() + PRINCIPAL_CACHE_SECONDS, principal)
    else:
        _principal_cache.pop(token, None)
    return principal


async def _resolve_principal_uncached(token: str) -> Optional[dict]:
    sess = await db.app_sessions.find_one({"token": token}, {"_id": 0})
    if not sess or datetime.now(timezone.utc) >= datetime.fromisoformat(sess["expires_at"]):
        return None
    user_id = sess.get("user_id", "admin")
    u = await db.app_users.find_one({"id": user_id}, {"_id": 0})
    if not u:
        if user_id != "admin":
            return None
        u = {"id": "admin", "username": "admin", "enabled_networks": ALL_NETWORK_IDS}
    return {
        "user_id": u["id"], "username": u["username"], "enabled_networks": _clean_networks(u.get("enabled_networks")),
        "settings_doc_id": SETTINGS_ID if u["id"] == "admin" else f"user:{u['id']}",
    }


async def _resolve_alchemy_key(principal: dict) -> str:
    doc = await db.app_settings.find_one({"id": principal["settings_doc_id"]}, {"_id": 0, "alchemy_api_key": 1})
    key = doc.get("alchemy_api_key") if doc else None
    if not key and principal["user_id"] == "admin":
        key = os.environ.get("ALCHEMY_API_KEY")  # the deploy-level key only ever serves the original account
    if not key:
        raise HTTPException(503, "Configure sua chave Alchemy em Configurações antes de consultar carteiras.")
    return key


class SettingsPasswordCreate(BaseModel):
    password: str = Field(min_length=4, max_length=100)


class SettingsLoginIn(BaseModel):
    password: str = Field(min_length=1, max_length=100)


class SettingsPasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=100)
    new_password: str = Field(min_length=4, max_length=100)


class AlchemyKeyIn(BaseModel):
    api_key: str = Field(min_length=10, max_length=200)


class ScanConfigIn(BaseModel):
    concurrency: int = Field(ge=1, le=10)


DEFAULT_SCAN_CONCURRENCY = 5


async def _resolve_scan_concurrency(principal: dict) -> int:
    doc = await db.app_settings.find_one({"id": principal["settings_doc_id"]}, {"_id": 0, "scan_concurrency": 1})
    return (doc or {}).get("scan_concurrency") or DEFAULT_SCAN_CONCURRENCY


async def _get_settings_doc(doc_id: str) -> dict:
    doc = await db.app_settings.find_one({"id": doc_id}, {"_id": 0})
    return doc or {"id": doc_id, "password_hash": None, "session_token": None, "session_expires_at": None, "alchemy_api_key": None}


async def _require_settings_session(doc_id: str, x_settings_token: Optional[str]) -> None:
    doc = await _get_settings_doc(doc_id)
    if not doc.get("password_hash"):
        raise HTTPException(401, "Defina uma senha de configurações primeiro.")
    if not x_settings_token or x_settings_token != doc.get("session_token"):
        raise HTTPException(401, "Sessão inválida. Faça login novamente.")
    expires = doc.get("session_expires_at")
    if not expires or datetime.now(timezone.utc) > datetime.fromisoformat(expires):
        raise HTTPException(401, "Sessão expirada. Faça login novamente.")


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


def _validate_networks(chain_type: str, networks: List[str], principal: dict) -> List[str]:
    nets = list(dict.fromkeys(networks))
    allowed = set(user_networks(principal, chain_type))
    for n in nets:
        info = alchemy.NETWORKS.get(n)
        if not info or info["type"] != chain_type:
            raise HTTPException(422, f"Rede '{n}' não é compatível com este endereço.")
        if n not in allowed:
            raise HTTPException(403, f"Rede '{n}' não está habilitada no seu perfil.")
    return nets


async def _get_wallet(wallet_id: str, owner_id: str) -> dict:
    w = await db.wallets.find_one({"id": wallet_id, "owner_id": owner_id}, {"_id": 0, "address_key": 0})
    if not w:
        raise HTTPException(404, "Carteira não encontrada.")
    return w


def _wallet_networks(wallet: dict, principal: dict) -> List[str]:
    enabled = set(principal["enabled_networks"])
    return [n for n in wallet["networks"] if n in enabled]


async def _fetch_payload(chain_type: str, address: str, networks: List[str], api_key: str) -> dict:
    if chain_type == "tron":
        payload = await alchemy.fetch_tron_balance(address, api_key)
    elif chain_type == "bitcoin":
        payload = await alchemy.fetch_bitcoin_balance(address, api_key)
    else:
        payload = await alchemy.fetch_assets(address, networks, api_key)
    payload["total_usd"] = round(sum(t["value_usd"] or 0 for t in payload["tokens"]), 2)
    payload["unpriced_count"] = sum(1 for t in payload["tokens"] if t["value_usd"] is None)
    return payload


async def _assets_for(wallet: dict, principal: dict, api_key: str, refresh: bool = False) -> dict:
    now = datetime.now(timezone.utc)
    nets = _wallet_networks(wallet, principal)
    if not nets:
        raise HTTPException(409, "Nenhuma rede desta carteira está habilitada no seu perfil.")
    if not refresh:
        c = await db.asset_cache.find_one({"wallet_id": wallet["id"]}, {"_id": 0})
        if c:
            age = (now - datetime.fromisoformat(c["fetched_at"])).total_seconds()
            if age < CACHE_TTL_SECONDS:
                return {**c["payload"], "fetched_at": c["fetched_at"], "cached": True}
    payload = await _fetch_payload(wallet["chain_type"], wallet["address"], nets, api_key)
    fetched_at = now.isoformat()
    if payload["total_usd"] <= 0:  # never persist a zero balance; "Verificar saldos" is what discards the wallet
        return {**payload, "fetched_at": fetched_at, "cached": False, "empty": True}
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
_job_cancel_events: dict[str, asyncio.Event] = {}  # set by POST /import-jobs/{id}/cancel: stops firing new Alchemy requests right away
_owner_scan_locks: dict[str, asyncio.Lock] = {}  # balance checks run one job at a time per account (FIFO)
_cancelled_jobs: set[str] = set()  # jobs whose wallets were wiped by "Limpar carteiras" (or explicitly cancelled) while still running
_background_tasks: set[asyncio.Task] = set()  # keeps fire-and-forget tasks (e.g. cache purge) alive until they finish


def _track_background(task: asyncio.Task) -> None:
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def _run_scan_job(job_id: str, items: List[dict], api_key: str, owner_id: str, concurrency: int = DEFAULT_SCAN_CONCURRENCY) -> None:
    by_addr = {it["address"]: it for it in items}
    evm_sol_items = [{"address": it["address"], "networks": it["networks"]} for it in items if it["chain_type"] in ("evm", "solana")]
    tron_addrs = [it["address"] for it in items if it["chain_type"] == "tron"]
    btc_addrs = [it["address"] for it in items if it["chain_type"] == "bitcoin"]
    pause_event = asyncio.Event()
    pause_event.set()
    cancel_event = asyncio.Event()
    _job_pause_events[job_id] = pause_event
    _job_cancel_events[job_id] = cancel_event
    lock = _owner_scan_locks.setdefault(owner_id, asyncio.Lock())
    try:
        async with lock:
            if not await db.import_jobs.find_one({"id": job_id}, {"_id": 1}):
                return
            if job_id in _cancelled_jobs:  # cancelled while still "waiting" for the lock: never fire a single request
                await db.import_jobs.update_one({"id": job_id}, {"$set": {"status": "cancelled", "waiting": False}})
                return
            await db.import_jobs.update_one({"id": job_id}, {"$set": {"waiting": False}})
            await _scan_wallets(job_id, api_key, owner_id, by_addr, evm_sol_items, tron_addrs, btc_addrs, pause_event, cancel_event, concurrency)
    finally:
        _job_pause_events.pop(job_id, None)
        _job_cancel_events.pop(job_id, None)
        _cancelled_jobs.discard(job_id)
        await db.import_jobs.update_one({"id": job_id}, {"$unset": {"items": ""}})  # only needed to resume after a restart; drop it once done


# Candidate items never get written to "wallets" until a balance > 0 comes back (that's the whole point:
# a bulk import of millions of addresses must never turn into millions of rows while they're unverified).
# A candidate with "existing_id" (used by the rescan flow) refers to an already-stored wallet: it gets
# updated if still funded, or deleted if it has gone to zero. A candidate with no "existing_id" (fresh
# import) is only ever inserted when funded; if it comes back at zero it is simply never written at all.
async def _scan_wallets(job_id, api_key, owner_id, by_addr, evm_sol_items, tron_addrs, btc_addrs, pause_event, cancel_event, concurrency: int = DEFAULT_SCAN_CONCURRENCY) -> None:
    state = {"processed": 0, "with_balance": 0, "retrying": False}
    errored: set[str] = set()

    async def on_chunk(result: dict):
        if job_id in _cancelled_jobs:  # wallets were wiped by "Limpar carteiras" mid-scan: stop writing them back
            return
        now_iso = datetime.now(timezone.utc).isoformat()
        insert_docs, update_ops, cache_ops, delete_ids = [], [], [], []
        for addr, r in result.items():
            item = by_addr[addr]
            if r.get("error"):
                errored.add(addr)
            else:
                errored.discard(addr)
                total = round(sum(t["value_usd"] or 0 for t in r["tokens"]), 2)
                existing_id = item.get("existing_id")
                if total > 0:
                    state["with_balance"] += 1
                    wid = existing_id or str(uuid.uuid4())
                    if existing_id:
                        update_ops.append(UpdateOne({"id": existing_id}, {"$set": {"balance_usd": total, "balance_checked_at": now_iso, "balance_error": None}}))
                    else:
                        key = addr.lower() if item["chain_type"] == "evm" else addr
                        insert_docs.append({
                            "id": wid, "owner_id": owner_id, "label": item["label"], "address": addr, "address_key": key,
                            "chain_type": item["chain_type"], "networks": item["networks"], "source": item.get("source", "manual"),
                            "derivation_index": item.get("derivation_index"), "balance_usd": total, "balance_checked_at": now_iso,
                            "balance_error": None, "created_at": now_iso,
                        })
                    if r["tokens"]:
                        payload = {
                            "tokens": r["tokens"],
                            "partial_errors": r["partial_errors"],
                            "total_usd": total,
                            "unpriced_count": sum(1 for t in r["tokens"] if t["value_usd"] is None),
                        }
                        cache_ops.append(UpdateOne({"wallet_id": wid}, {"$set": {"wallet_id": wid, "fetched_at": now_iso, "payload": payload}}, upsert=True))
                elif existing_id:  # a previously-funded wallet has gone to zero: discard it like any other
                    delete_ids.append(existing_id)
            if not state["retrying"]:
                state["processed"] += 1
        if insert_docs:
            try:
                await db.wallets.insert_many(insert_docs, ordered=False)
            except BulkWriteError:
                pass  # same address already stored by another job for this owner: harmless to skip
        if update_ops:
            await db.wallets.bulk_write(update_ops, ordered=False)
        if cache_ops:
            await db.asset_cache.bulk_write(cache_ops, ordered=False)
        if delete_ids:
            await db.wallets.delete_many({"id": {"$in": delete_ids}})
            await db.asset_cache.delete_many({"wallet_id": {"$in": delete_ids}})
        await db.import_jobs.update_one({"id": job_id}, {"$set": {"processed": state["processed"], "with_balance": state["with_balance"]}})

    async def on_single(addr, res):
        await on_chunk({addr: res})

    def build_tasks(only: Optional[set]):
        keep = (lambda a: only is None or a in only)
        evm_sol = [i for i in evm_sol_items if keep(i["address"])]
        tron = [a for a in tron_addrs if keep(a)]
        btc = [a for a in btc_addrs if keep(a)]
        out = []
        if evm_sol:
            out.append(alchemy.fetch_assets_bulk(evm_sol, api_key, on_chunk=on_chunk, concurrency=concurrency, pause_event=pause_event, cancel_event=cancel_event))
        if tron:
            out.append(alchemy.fetch_tron_balances_bulk(tron, api_key, on_single, concurrency=max(1, concurrency - 2), pause_event=pause_event, cancel_event=cancel_event))
        if btc:
            out.append(alchemy.fetch_bitcoin_balances_bulk(btc, api_key, on_single, concurrency=concurrency, pause_event=pause_event, cancel_event=cancel_event))
        return out

    try:
        tasks = build_tasks(None)
        if tasks:
            await asyncio.gather(*tasks)
        for _ in range(2):  # addresses that hit a rate limit get another pass once the provider calms down
            if not errored or cancel_event.is_set():
                break
            await asyncio.sleep(10)
            state["retrying"] = True
            retry = build_tasks(set(errored))
            if retry:
                await asyncio.gather(*retry)
        # addresses still failing after every retry are dropped unconfirmed rather than kept forever:
        # re-running the same import (the phrase/address is still on the user's side) will check them again
        await db.import_jobs.update_one({"id": job_id}, {"$set": {"status": "cancelled" if cancel_event.is_set() else "done"}})
    except Exception:
        logger.exception("scan job %s failed", job_id)
        await db.import_jobs.update_one({"id": job_id}, {"$set": {"status": "error"}})


@api_router.get("/networks")
async def list_networks(request: Request):
    enabled = set(request.state.principal["enabled_networks"])
    return [{"id": k, "name": v["name"], "type": v["type"]} for k, v in alchemy.NETWORKS.items() if k in enabled]


class NetworksIn(BaseModel):
    enabled: List[str] = Field(min_length=1, max_length=len(ALL_NETWORK_IDS))


@api_router.get("/profile/networks")
async def get_profile_networks(request: Request):
    return {
        "available": [{"id": k, "name": v["name"], "type": v["type"]} for k, v in alchemy.NETWORKS.items()],
        "enabled": request.state.principal["enabled_networks"],
    }


@api_router.put("/profile/networks")
async def set_profile_networks(body: NetworksIn, request: Request):
    unknown = [n for n in body.enabled if n not in alchemy.NETWORKS]
    if unknown:
        raise HTTPException(422, f"Rede desconhecida: {unknown[0]}")
    enabled = _clean_networks(body.enabled)
    user_id = request.state.principal["user_id"]
    res = await db.app_users.update_one({"id": user_id}, {"$set": {"enabled_networks": enabled}})
    if not res.matched_count:
        await db.app_users.insert_one({"id": user_id, "username": request.state.principal["username"], "password_hash": None, "enabled_networks": enabled, "created_at": datetime.now(timezone.utc).isoformat()})
    for t in [t for t, (_, pr) in _principal_cache.items() if pr["user_id"] == user_id]:
        _principal_cache.pop(t, None)
    return {"enabled": enabled}


@api_router.get("/wallets")
async def list_wallets(request: Request, skip: int = Query(0, ge=0), limit: int = Query(50, ge=1, le=500), sort: str = "balance_desc", balance: str = "all"):
    query = {"owner_id": request.state.principal["user_id"]}
    if balance == "funded":
        query["balance_usd"] = {"$gt": 0}
    elif balance == "zero":
        query["balance_usd"] = {"$lte": 0}
    total = await db.wallets.count_documents(query)
    sort_spec = [("balance_usd", DESCENDING), ("id", ASCENDING)] if sort == "balance_desc" else [("created_at", ASCENDING), ("id", ASCENDING)]
    items = await db.wallets.find(query, {"_id": 0, "address_key": 0}).sort(sort_spec).skip(skip).limit(limit).to_list(limit)
    return {"items": items, "total": total}


@api_router.get("/wallets/export.csv")
async def export_wallets_csv(request: Request, balance: str = "funded"):
    query = {"owner_id": request.state.principal["user_id"]}
    if balance == "funded":
        query["balance_usd"] = {"$gt": 0}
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
async def bulk_import_wallets(body: BulkImportIn, request: Request):
    principal = request.state.principal
    owner_id = principal["user_id"]
    allowed_types = allowed_chain_types(principal)
    seen, candidates, duplicates, invalid = set(), [], 0, 0
    for item in body.addresses:
        addr = item.address.strip()
        chain_type = alchemy.detect_chain_type(addr)
        if chain_type is None or chain_type != item.chain_type or chain_type not in allowed_types:
            invalid += 1
            continue
        key = addr.lower() if chain_type == "evm" else addr
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        candidates.append({
            "address": addr,
            "address_key": key,
            "chain_type": chain_type,
            "networks": user_networks(principal, chain_type),
            "source": "seed_import",
            "derivation_index": item.derivation_index,
            "label": (item.label or "").strip() or f"Conta {item.derivation_index}",
        })
    if not candidates:
        raise HTTPException(422, "Nenhum endereço válido para importar.")
    # an address already stored (confirmed funded) doesn't need to be checked again
    existing_keys = set()
    cursor = db.wallets.find({"owner_id": owner_id, "address_key": {"$in": [c["address_key"] for c in candidates]}}, {"_id": 0, "address_key": 1})
    async for d in cursor:
        existing_keys.add(d["address_key"])
    to_scan = [c for c in candidates if c["address_key"] not in existing_keys]
    duplicates += len(candidates) - len(to_scan)
    job_id = str(uuid.uuid4())
    now_iso = datetime.now(timezone.utc).isoformat()
    api_key = await _resolve_alchemy_key(principal) if to_scan else None
    concurrency = await _resolve_scan_concurrency(principal) if to_scan else DEFAULT_SCAN_CONCURRENCY
    items = [{k: v for k, v in c.items() if k != "address_key"} for c in to_scan]
    await db.import_jobs.insert_one({
        "id": job_id,
        "owner_id": owner_id,
        "total": len(items),
        "processed": 0,
        "with_balance": 0,
        "duplicates": duplicates,
        "invalid": invalid,
        "status": "running" if items else "done",
        "waiting": bool(items),
        "paused": False,
        "created_at": now_iso,
        "items": items,  # never surfaced as "carteiras"; only kept so a server restart can resume the scan
    })
    if items:
        asyncio.create_task(_run_scan_job(job_id, items, api_key, owner_id, concurrency))
    return {"job_id": job_id, "queued": len(items), "duplicates": duplicates, "invalid": invalid}


@api_router.get("/import-jobs")
async def get_import_jobs(request: Request, ids: str = Query("", max_length=8000)):
    wanted = [i for i in dict.fromkeys(ids.split(",")) if i][:200]
    if not wanted:
        return []
    return await db.import_jobs.find({"id": {"$in": wanted}, "owner_id": request.state.principal["user_id"]}, {"_id": 0, "items": 0}).to_list(len(wanted))


@api_router.get("/import-jobs/{job_id}")
async def get_import_job(job_id: str, request: Request):
    job = await db.import_jobs.find_one({"id": job_id, "owner_id": request.state.principal["user_id"]}, {"_id": 0, "items": 0})
    if not job:
        raise HTTPException(404, "Importação não encontrada.")
    return job


@api_router.post("/import-jobs/{job_id}/pause")
async def pause_import_job(job_id: str, request: Request):
    job = await db.import_jobs.find_one({"id": job_id, "owner_id": request.state.principal["user_id"]}, {"_id": 1})
    event = _job_pause_events.get(job_id)
    if not job or event is None:
        raise HTTPException(404, "Importação não encontrada ou já concluída.")
    event.clear()
    await db.import_jobs.update_one({"id": job_id}, {"$set": {"paused": True}})
    return await db.import_jobs.find_one({"id": job_id}, {"_id": 0, "items": 0})


@api_router.post("/import-jobs/{job_id}/resume")
async def resume_import_job(job_id: str, request: Request):
    job = await db.import_jobs.find_one({"id": job_id, "owner_id": request.state.principal["user_id"]}, {"_id": 1})
    event = _job_pause_events.get(job_id)
    if not job or event is None:
        raise HTTPException(404, "Importação não encontrada ou já concluída.")
    event.set()
    await db.import_jobs.update_one({"id": job_id}, {"$set": {"paused": False}})
    return await db.import_jobs.find_one({"id": job_id}, {"_id": 0, "items": 0})


@api_router.post("/import-jobs/cancel-all")
async def cancel_all_import_jobs(request: Request):
    owner_id = request.state.principal["user_id"]
    ids = [j["id"] async for j in db.import_jobs.find({"owner_id": owner_id, "status": "running"}, {"_id": 0, "id": 1})]
    for job_id in ids:
        _cancelled_jobs.add(job_id)
        if job_id in _job_cancel_events:
            _job_cancel_events[job_id].set()
        if job_id in _job_pause_events:
            _job_pause_events[job_id].set()
    if ids:
        await db.import_jobs.update_many({"id": {"$in": ids}, "owner_id": owner_id}, {"$set": {"status": "cancelled", "waiting": False, "paused": False}})
    return {"cancelled": len(ids)}


@api_router.post("/import-jobs/{job_id}/cancel")
async def cancel_import_job(job_id: str, request: Request):
    owner_id = request.state.principal["user_id"]
    job = await db.import_jobs.find_one({"id": job_id, "owner_id": owner_id}, {"_id": 1, "status": 1})
    if not job:
        raise HTTPException(404, "Importação não encontrada.")
    _cancelled_jobs.add(job_id)  # stop writing back any result already in flight
    cancel_event = _job_cancel_events.get(job_id)
    if cancel_event is not None:
        cancel_event.set()  # stop firing new Alchemy requests right away
    pause_event = _job_pause_events.get(job_id)
    if pause_event is not None:
        pause_event.set()  # unblock a paused job so it notices the cancellation instead of waiting forever
    if job["status"] == "running":
        await db.import_jobs.update_one({"id": job_id}, {"$set": {"status": "cancelled", "waiting": False, "paused": False}})
    return await db.import_jobs.find_one({"id": job_id}, {"_id": 0, "items": 0})


@api_router.post("/wallets/rescan", status_code=202)
async def rescan_wallets(request: Request):
    principal = request.state.principal
    owner_id = principal["user_id"]
    wallets = await db.wallets.find({"owner_id": owner_id}, {"_id": 0, "address_key": 0}).to_list(length=None)
    if not wallets:
        raise HTTPException(422, "Nenhuma carteira cadastrada.")
    items = [{
        "address": w["address"], "chain_type": w["chain_type"], "networks": nets,
        "label": w["label"], "derivation_index": w.get("derivation_index"), "source": w.get("source", "manual"),
        "existing_id": w["id"],
    } for w in wallets if (nets := _wallet_networks(w, principal))]
    if not items:
        raise HTTPException(422, "Nenhuma carteira com redes habilitadas no seu perfil.")
    api_key = await _resolve_alchemy_key(principal)
    concurrency = await _resolve_scan_concurrency(principal)
    job_id = str(uuid.uuid4())
    await db.import_jobs.insert_one({
        "id": job_id, "owner_id": owner_id, "total": len(items), "processed": 0, "with_balance": 0,
        "duplicates": 0, "invalid": 0, "status": "running", "waiting": True, "paused": False, "created_at": datetime.now(timezone.utc).isoformat(),
        "items": items,
    })
    asyncio.create_task(_run_scan_job(job_id, items, api_key, owner_id, concurrency))
    return {"job_id": job_id, "queued": len(items)}


async def _purge_asset_cache(wallet_ids: List[str]) -> None:
    for i in range(0, len(wallet_ids), 5000):
        await db.asset_cache.delete_many({"wallet_id": {"$in": wallet_ids[i:i + 5000]}})


@api_router.delete("/wallets", status_code=200)
async def clear_wallets(request: Request):
    owner_id = request.state.principal["user_id"]
    running = [j["id"] async for j in db.import_jobs.find({"owner_id": owner_id, "status": "running"}, {"_id": 0, "id": 1})]
    _cancelled_jobs.update(running)
    # collect ids first (needed to purge their cache), then delete wallets right away so the button responds fast even with a huge backlog
    wallet_ids = [w["id"] async for w in db.wallets.find({"owner_id": owner_id}, {"_id": 0, "id": 1}).batch_size(5000)]
    res = await db.wallets.delete_many({"owner_id": owner_id})
    await db.import_jobs.delete_many({"owner_id": owner_id})
    _portfolio_cache.pop(owner_id, None)
    if wallet_ids:
        _track_background(asyncio.create_task(_purge_asset_cache(wallet_ids)))  # cache cleanup can trail behind, nothing reads it for a gone owner
    return {"deleted": res.deleted_count}


@api_router.post("/wallets/purge-unfunded")
async def purge_unfunded_wallets(request: Request):
    # explicit cleanup of the caller's own legacy rows saved without a balance > 0; never touches other users
    owner_id = request.state.principal["user_id"]
    query = {"owner_id": owner_id, "$or": [{"balance_usd": {"$lte": 0}}, {"balance_usd": None}]}
    removed = 0
    while True:
        ids = [d["id"] async for d in db.wallets.find(query, {"_id": 0, "id": 1}).limit(5000)]
        if not ids:
            break
        await db.wallets.delete_many({"owner_id": owner_id, "id": {"$in": ids}})
        await db.asset_cache.delete_many({"wallet_id": {"$in": ids}})
        removed += len(ids)
    _portfolio_cache.pop(owner_id, None)
    return {"removed": removed}


@api_router.post("/wallets", status_code=201)
async def create_wallet(body: WalletIn, request: Request):
    principal = request.state.principal
    owner_id = principal["user_id"]
    address = body.address.strip()
    chain_type = alchemy.detect_chain_type(address)
    if not chain_type:
        raise HTTPException(422, "Endereço não reconhecido. Formatos aceitos: EVM (0x…), Solana, TRON (T…) e Bitcoin (1…, 3… ou bc1…).")
    if chain_type not in allowed_chain_types(principal):
        raise HTTPException(403, "Este tipo de carteira não está habilitado no seu perfil.")
    networks = _validate_networks(chain_type, body.networks, principal)
    key = address.lower() if chain_type == "evm" else address
    if await db.wallets.find_one({"owner_id": owner_id, "address_key": key}, {"_id": 1}):
        raise HTTPException(409, "Esta carteira já está cadastrada.")
    api_key = await _resolve_alchemy_key(principal)
    try:
        payload = await _fetch_payload(chain_type, address, networks, api_key)
    except AlchemyError as e:
        raise HTTPException(e.status, e.message)
    if payload["total_usd"] <= 0:
        raise HTTPException(422, "Esta carteira não tem saldo nas redes selecionadas, por isso não foi salva.")
    now_iso = datetime.now(timezone.utc).isoformat()
    doc = {
        "id": str(uuid.uuid4()),
        "owner_id": owner_id,
        "label": body.label.strip(),
        "address": address,
        "address_key": key,
        "chain_type": chain_type,
        "networks": networks,
        "source": "manual",
        "derivation_index": None,
        "balance_usd": payload["total_usd"],
        "balance_checked_at": now_iso,
        "balance_error": None,
        "created_at": now_iso,
    }
    try:
        await db.wallets.insert_one(dict(doc))
    except DuplicateKeyError:
        raise HTTPException(409, "Esta carteira já está cadastrada.")
    await db.asset_cache.update_one({"wallet_id": doc["id"]}, {"$set": {"wallet_id": doc["id"], "fetched_at": now_iso, "payload": payload}}, upsert=True)
    _portfolio_cache.pop(owner_id, None)
    doc.pop("address_key")
    return doc


@api_router.patch("/wallets/{wallet_id}")
async def update_wallet(wallet_id: str, body: WalletUpdate, request: Request):
    _portfolio_cache.pop(request.state.principal["user_id"], None)
    principal = request.state.principal
    w = await _get_wallet(wallet_id, principal["user_id"])
    upd = {}
    if body.label is not None:
        upd["label"] = body.label.strip()
    if body.networks is not None:
        upd["networks"] = _validate_networks(w["chain_type"], body.networks, principal)
        await db.asset_cache.delete_one({"wallet_id": wallet_id})
    if upd:
        await db.wallets.update_one({"id": wallet_id}, {"$set": upd})
    return await _get_wallet(wallet_id, principal["user_id"])


@api_router.delete("/wallets/{wallet_id}", status_code=204)
async def delete_wallet(wallet_id: str, request: Request):
    _portfolio_cache.pop(request.state.principal["user_id"], None)
    owner_id = request.state.principal["user_id"]
    res = await db.wallets.delete_one({"id": wallet_id, "owner_id": owner_id})
    if not res.deleted_count:
        raise HTTPException(404, "Carteira não encontrada.")
    await db.asset_cache.delete_one({"wallet_id": wallet_id})


@api_router.get("/wallets/{wallet_id}")
async def get_wallet(wallet_id: str, request: Request):
    return await _get_wallet(wallet_id, request.state.principal["user_id"])


@api_router.get("/wallets/{wallet_id}/assets")
async def wallet_assets(wallet_id: str, request: Request, refresh: bool = False):
    principal = request.state.principal
    w = await _get_wallet(wallet_id, principal["user_id"])
    api_key = await _resolve_alchemy_key(principal)
    try:
        return await _assets_for(w, principal, api_key, refresh)
    except AlchemyError as e:
        raise HTTPException(e.status, e.message)


@api_router.get("/wallets/{wallet_id}/transfers")
async def wallet_transfers(wallet_id: str, request: Request, page_key: Optional[str] = None, limit: int = Query(25, ge=1, le=100), networks: Optional[str] = None):
    principal = request.state.principal
    w = await _get_wallet(wallet_id, principal["user_id"])
    api_key = await _resolve_alchemy_key(principal)
    try:
        if w["chain_type"] == "evm":
            enabled = _wallet_networks(w, principal)
            nets = [n for n in (networks.split(",") if networks else enabled) if n in enabled]
            if not nets:
                raise HTTPException(422, "Selecione ao menos uma rede da carteira.")
            if len(nets) > 5:
                raise HTTPException(422, "A Alchemy aceita no máximo 5 redes por consulta de histórico.")
            return await alchemy.fetch_evm_transfers(w["address"], nets, page_key, limit, api_key)
        if w["chain_type"] == "solana":
            return await alchemy.fetch_solana_signatures(w["address"], page_key, limit, api_key)
        return {"transfers": [], "partial_errors": [], "next_page": None, "unsupported": True}
    except AlchemyError as e:
        raise HTTPException(e.status, e.message)


_portfolio_cache: dict[str, tuple[float, dict]] = {}
PORTFOLIO_CACHE_SECONDS = 4


@api_router.get("/portfolio")
async def portfolio(request: Request):
    owner_id = request.state.principal["user_id"]
    hit = _portfolio_cache.get(owner_id)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    result = await _build_portfolio(owner_id)
    _portfolio_cache[owner_id] = (time.monotonic() + PORTFOLIO_CACHE_SECONDS, result)
    return result


async def _build_portfolio(owner_id: str) -> dict:
    total_usd = 0.0
    agg = await db.wallets.aggregate([{"$match": {"owner_id": owner_id}}, {"$group": {"_id": None, "total": {"$sum": "$balance_usd"}}}]).to_list(1)
    if agg:
        total_usd = round(agg[0]["total"], 2)
    total_wallets = await db.wallets.count_documents({"owner_id": owner_id})
    with_balance = await db.wallets.count_documents({"owner_id": owner_id, "balance_usd": {"$gt": 0}})
    pending = await db.wallets.count_documents({"owner_id": owner_id, "balance_checked_at": None})
    verifying_agg = await db.import_jobs.aggregate([
        {"$match": {"owner_id": owner_id, "status": "running"}},
        {"$group": {"_id": None, "remaining": {"$sum": {"$subtract": ["$total", "$processed"]}}}},
    ]).to_list(1)
    if verifying_agg:
        pending += max(0, verifying_agg[0]["remaining"])  # addresses still being checked server-side, not yet stored as wallets
    top_wallets = await db.wallets.find({"owner_id": owner_id}, {"_id": 0, "address_key": 0}).sort("balance_usd", DESCENDING).limit(12).to_list(12)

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
async def settings_status(request: Request):
    doc = await _get_settings_doc(request.state.principal["settings_doc_id"])
    return {"password_set": bool(doc.get("password_hash"))}


@api_router.post("/settings/password", status_code=201)
async def create_settings_password(body: SettingsPasswordCreate, request: Request):
    doc_id = request.state.principal["settings_doc_id"]
    doc = await _get_settings_doc(doc_id)
    if doc.get("password_hash"):
        raise HTTPException(409, "Senha já configurada. Use a troca de senha.")
    password_hash = bcrypt.hashpw(body.password.encode(), bcrypt.gensalt()).decode()
    await db.app_settings.update_one({"id": doc_id}, {"$set": {"id": doc_id, "password_hash": password_hash}}, upsert=True)
    return {"password_set": True}


@api_router.post("/settings/login")
async def settings_login(body: SettingsLoginIn, request: Request):
    doc_id = request.state.principal["settings_doc_id"]
    doc = await _get_settings_doc(doc_id)
    if not doc.get("password_hash") or not bcrypt.checkpw(body.password.encode(), doc["password_hash"].encode()):
        raise HTTPException(401, "Senha incorreta.")
    token = secrets_lib.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(minutes=SETTINGS_SESSION_TTL_MINUTES)).isoformat()
    await db.app_settings.update_one({"id": doc_id}, {"$set": {"session_token": token, "session_expires_at": expires}})
    return {"token": token, "expires_at": expires}


@api_router.post("/settings/logout")
async def settings_logout(request: Request, x_settings_token: Optional[str] = Header(default=None)):
    doc_id = request.state.principal["settings_doc_id"]
    await db.app_settings.update_one({"id": doc_id}, {"$set": {"session_token": None, "session_expires_at": None}})
    return {"ok": True}


@api_router.post("/settings/change-password")
async def change_settings_password(body: SettingsPasswordChange, request: Request, x_settings_token: Optional[str] = Header(default=None)):
    doc_id = request.state.principal["settings_doc_id"]
    await _require_settings_session(doc_id, x_settings_token)
    doc = await _get_settings_doc(doc_id)
    if not bcrypt.checkpw(body.current_password.encode(), doc["password_hash"].encode()):
        raise HTTPException(401, "Senha atual incorreta.")
    new_hash = bcrypt.hashpw(body.new_password.encode(), bcrypt.gensalt()).decode()
    await db.app_settings.update_one({"id": doc_id}, {"$set": {"password_hash": new_hash, "session_token": None, "session_expires_at": None}})
    return {"ok": True}


@api_router.get("/settings/alchemy-key")
async def get_alchemy_key_status(request: Request, x_settings_token: Optional[str] = Header(default=None)):
    principal = request.state.principal
    doc_id = principal["settings_doc_id"]
    await _require_settings_session(doc_id, x_settings_token)
    doc = await _get_settings_doc(doc_id)
    custom = doc.get("alchemy_api_key")
    current = custom or (os.environ.get("ALCHEMY_API_KEY", "") if principal["user_id"] == "admin" else "")
    preview = f"••••{current[-4:]}" if current else None
    return {"configured": bool(current), "preview": preview, "custom": bool(custom)}


@api_router.put("/settings/alchemy-key")
async def set_alchemy_key(body: AlchemyKeyIn, request: Request, x_settings_token: Optional[str] = Header(default=None)):
    principal = request.state.principal
    doc_id = principal["settings_doc_id"]
    await _require_settings_session(doc_id, x_settings_token)
    api_key = body.api_key.strip()
    try:
        await alchemy.test_api_key(api_key)
    except AlchemyError as e:
        raise HTTPException(422, f"Chave inválida: {e.message}")
    await db.app_settings.update_one(
        {"id": doc_id},
        {"$set": {"alchemy_api_key": api_key, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    return {"configured": True, "preview": f"••••{api_key[-4:]}"}


@api_router.get("/settings/scan-config")
async def get_scan_config(request: Request, x_settings_token: Optional[str] = Header(default=None)):
    principal = request.state.principal
    await _require_settings_session(principal["settings_doc_id"], x_settings_token)
    return {"concurrency": await _resolve_scan_concurrency(principal), "default": DEFAULT_SCAN_CONCURRENCY}


@api_router.put("/settings/scan-config")
async def set_scan_config(body: ScanConfigIn, request: Request, x_settings_token: Optional[str] = Header(default=None)):
    principal = request.state.principal
    doc_id = principal["settings_doc_id"]
    await _require_settings_session(doc_id, x_settings_token)
    await db.app_settings.update_one({"id": doc_id}, {"$set": {"scan_concurrency": body.concurrency}})
    return {"concurrency": body.concurrency}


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


@app.middleware("http")
async def require_app_login(request: Request, call_next):
    path = request.url.path
    if request.method == "OPTIONS" or not path.startswith("/api") or path in PUBLIC_API_PATHS:
        return await call_next(request)
    principal = await _resolve_principal(_bearer(request))
    if not principal:
        return JSONResponse({"detail": "Faça login para continuar."}, status_code=401)
    request.state.principal = principal
    return await call_next(request)


@api_router.post("/auth/login")
async def app_login(body: AppLoginIn, request: Request):
    admin_user, admin_pwd = os.environ.get("APP_LOGIN_USER"), os.environ.get("APP_LOGIN_PASSWORD")
    uname = body.username.strip().lower()
    ip = "*"
    fails, until = _login_fails.get(ip, (0, 0.0))
    if until > time.time():
        raise HTTPException(429, "Muitas tentativas. Aguarde um minuto e tente de novo.")
    admin_ok = bool(admin_user and admin_pwd) and bool(
        hmac.compare_digest(uname.encode(), admin_user.strip().lower().encode())
        & hmac.compare_digest(body.password.encode(), admin_pwd.encode())
    )
    user_id = "admin"
    if not admin_ok:
        secondary = await db.app_users.find_one({"username": uname}, {"_id": 0})
        secondary_ok = bool(secondary) and bool(secondary.get("password_hash")) and bcrypt.checkpw(body.password.encode(), secondary["password_hash"].encode())
        if not secondary_ok:
            fails += 1
            _login_fails[ip] = (0, time.time() + LOGIN_LOCK_SECONDS) if fails >= LOGIN_MAX_FAILS else (fails, 0.0)
            raise HTTPException(401, "Usuário ou senha incorretos.")
        user_id = secondary["id"]
    _login_fails.pop(ip, None)
    token = secrets_lib.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    await db.app_sessions.delete_many({"expires_at": {"$lt": now.isoformat()}})
    await db.app_sessions.insert_one({"token": token, "user_id": user_id, "expires_at": (now + timedelta(hours=APP_SESSION_TTL_HOURS)).isoformat()})
    return {"token": token}


@api_router.get("/auth/me")
async def app_me(request: Request):
    p = request.state.principal
    return {"ok": True, "username": p["username"], "enabled_networks": p["enabled_networks"], "allowed_chain_types": sorted(allowed_chain_types(p))}


@api_router.post("/auth/logout")
async def app_logout(request: Request):
    token = _bearer(request)
    if token:
        _principal_cache.pop(token, None)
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

async def _resume_scan_jobs() -> None:
    # jobs interrupted by a restart start their saved candidate list over, oldest first (idempotent:
    # addresses already stored just hit a harmless duplicate-key skip)
    try:
        jobs = await db.import_jobs.find({"status": "running"}, {"_id": 0}).sort("created_at", ASCENDING).to_list(None)
        for job in jobs:
            items = job.get("items") or []
            owner = job["owner_id"]
            principal = {"user_id": owner, "username": owner, "enabled_networks": ALL_NETWORK_IDS, "settings_doc_id": SETTINGS_ID if owner == "admin" else f"user:{owner}"}
            try:
                api_key = await _resolve_alchemy_key(principal) if items else None
                concurrency = await _resolve_scan_concurrency(principal) if items else DEFAULT_SCAN_CONCURRENCY
            except HTTPException:
                api_key = None
                concurrency = DEFAULT_SCAN_CONCURRENCY
            if not items or not api_key:
                await db.import_jobs.update_one({"id": job["id"]}, {"$set": {"status": "done" if not items else "error", "waiting": False}})
                continue
            await db.import_jobs.update_one({"id": job["id"]}, {"$set": {"paused": False, "processed": 0, "with_balance": 0}})
            asyncio.create_task(_run_scan_job(job["id"], items, api_key, owner, concurrency))
    except Exception:
        logger.exception("could not resume scan jobs")


@app.on_event("startup")
async def start_index_build():
    with suppress(Exception):
        await db.wallets.drop_index("address_key")  # superseded by the per-owner compound unique index
    app.state.index_task = asyncio.create_task(ensure_indexes())  # background: a big index build must not block boot
    await _seed_users()
    # wallets/jobs created before owner_id existed belong to the original (admin) account
    await db.wallets.update_many({"owner_id": {"$exists": False}}, {"$set": {"owner_id": "admin"}})
    await db.import_jobs.update_many({"owner_id": {"$exists": False}}, {"$set": {"owner_id": "admin"}})
    asyncio.create_task(_resume_scan_jobs())

@app.on_event("shutdown")
async def shutdown_db_client():
    app.state.index_task.cancel()  # stop a build still running before its client closes
    with suppress(asyncio.CancelledError):
        await app.state.index_task
    client.close()