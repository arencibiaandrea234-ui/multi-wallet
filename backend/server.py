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
from datetime import datetime, timezone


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
    ],
    "asset_cache": [
        IndexModel([("wallet_id", ASCENDING)], name="wallet_id", unique=True),
    ],
    "status_checks": [
        IndexModel([("id", ASCENDING)], name="id", unique=True),
        IndexModel([("timestamp", DESCENDING)], name="timestamp_desc"),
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


class WalletIn(BaseModel):
    label: str = Field(min_length=1, max_length=60, pattern=r"\S")
    address: str = Field(min_length=1, max_length=100)
    networks: List[str] = Field(min_length=1, max_length=10)


class WalletUpdate(BaseModel):
    label: Optional[str] = Field(default=None, min_length=1, max_length=60, pattern=r"\S")
    networks: Optional[List[str]] = Field(default=None, min_length=1, max_length=10)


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
    payload = await alchemy.fetch_assets(wallet["address"], wallet["networks"])
    payload["total_usd"] = round(sum(t["value_usd"] or 0 for t in payload["tokens"]), 2)
    payload["unpriced_count"] = sum(1 for t in payload["tokens"] if t["value_usd"] is None)
    fetched_at = now.isoformat()
    await db.asset_cache.update_one(
        {"wallet_id": wallet["id"]},
        {"$set": {"wallet_id": wallet["id"], "fetched_at": fetched_at, "payload": payload}},
        upsert=True,
    )
    return {**payload, "fetched_at": fetched_at, "cached": False}


@api_router.get("/networks")
async def list_networks():
    return [{"id": k, "name": v["name"], "type": v["type"]} for k, v in alchemy.NETWORKS.items()]


@api_router.get("/wallets")
async def list_wallets():
    return await db.wallets.find({}, {"_id": 0, "address_key": 0}).sort("created_at", 1).to_list(500)


@api_router.post("/wallets", status_code=201)
async def create_wallet(body: WalletIn):
    address = body.address.strip()
    chain_type = alchemy.detect_chain_type(address)
    if not chain_type:
        raise HTTPException(422, "Endereço não reconhecido. A Alchemy atende endereços EVM (0x…) e Solana; Bitcoin e similares não são suportados.")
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
        return await alchemy.fetch_solana_signatures(w["address"], page_key, limit)
    except AlchemyError as e:
        raise HTTPException(e.status, e.message)


@api_router.get("/portfolio")
async def portfolio(refresh: bool = False):
    wallets = await db.wallets.find({}, {"_id": 0, "address_key": 0}).sort("created_at", 1).to_list(500)
    sem = asyncio.Semaphore(3)

    async def one(w):
        async with sem:
            try:
                return w, await _assets_for(w, refresh), None
            except AlchemyError as e:
                return w, None, e.message

    results = await asyncio.gather(*(one(w) for w in wallets))
    rows, by_network, holdings, fetched = [], {}, [], []
    total = 0.0
    unpriced = 0
    for w, data, err in results:
        if err or not data:
            rows.append({"wallet": w, "error": err})
            continue
        total += data["total_usd"]
        unpriced += data["unpriced_count"]
        fetched.append(data["fetched_at"])
        rows.append({
            "wallet": w,
            "total_usd": data["total_usd"],
            "token_count": len(data["tokens"]),
            "unpriced_count": data["unpriced_count"],
            "partial_errors": data["partial_errors"],
            "error": None,
        })
        for t in data["tokens"]:
            if t["value_usd"] is not None:
                by_network[t["network"]] = by_network.get(t["network"], 0) + t["value_usd"]
                holdings.append({**t, "wallet_id": w["id"], "wallet_label": w["label"]})
    holdings.sort(key=lambda x: x["value_usd"], reverse=True)
    return {
        "total_usd": round(total, 2),
        "unpriced_count": unpriced,
        "wallets": rows,
        "by_network": sorted(
            [{"network": k, "name": alchemy.NETWORKS.get(k, {}).get("name", k), "value_usd": round(v, 2)} for k, v in by_network.items()],
            key=lambda x: x["value_usd"], reverse=True,
        ),
        "top_holdings": holdings[:15],
        "oldest_fetch": min(fetched) if fetched else None,
    }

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

@app.on_event("shutdown")
async def shutdown_db_client():
    app.state.index_task.cancel()  # stop a build still running before its client closes
    with suppress(asyncio.CancelledError):
        await app.state.index_task
    client.close()