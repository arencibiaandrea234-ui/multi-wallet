import asyncio
import os
import random
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import httpx

HOST = "https://api.g.alchemy.com"
SOLANA_RPC = "https://solana-mainnet.g.alchemy.com"

NETWORKS = {
    "eth-mainnet": {"name": "Ethereum", "type": "evm", "symbol": "ETH", "decimals": 18},
    "base-mainnet": {"name": "Base", "type": "evm", "symbol": "ETH", "decimals": 18},
    "arb-mainnet": {"name": "Arbitrum", "type": "evm", "symbol": "ETH", "decimals": 18},
    "opt-mainnet": {"name": "Optimism", "type": "evm", "symbol": "ETH", "decimals": 18},
    "polygon-mainnet": {"name": "Polygon", "type": "evm", "symbol": "POL", "decimals": 18},
    "bnb-mainnet": {"name": "BNB Chain", "type": "evm", "symbol": "BNB", "decimals": 18},
    "avax-mainnet": {"name": "Avalanche", "type": "evm", "symbol": "AVAX", "decimals": 18},
    "zksync-mainnet": {"name": "zkSync", "type": "evm", "symbol": "ETH", "decimals": 18},
    "linea-mainnet": {"name": "Linea", "type": "evm", "symbol": "ETH", "decimals": 18},
    "scroll-mainnet": {"name": "Scroll", "type": "evm", "symbol": "ETH", "decimals": 18},
    "berachain-mainnet": {"name": "Berachain", "type": "evm", "symbol": "BERA", "decimals": 18},
    "monad-mainnet": {"name": "Monad", "type": "evm", "symbol": "MON", "decimals": 18},
    "unichain-mainnet": {"name": "Unichain", "type": "evm", "symbol": "ETH", "decimals": 18},
    "worldchain-mainnet": {"name": "World Chain", "type": "evm", "symbol": "ETH", "decimals": 18},
    "hyperliquid-mainnet": {"name": "HyperEVM", "type": "evm", "symbol": "HYPE", "decimals": 18},
    "celo-mainnet": {"name": "Celo", "type": "evm", "symbol": "CELO", "decimals": 18},
    "gnosis-mainnet": {"name": "Gnosis", "type": "evm", "symbol": "xDAI", "decimals": 18},
    "soneium-mainnet": {"name": "Soneium", "type": "evm", "symbol": "ETH", "decimals": 18},
    "ink-mainnet": {"name": "Ink", "type": "evm", "symbol": "ETH", "decimals": 18},
    "zora-mainnet": {"name": "Zora", "type": "evm", "symbol": "ETH", "decimals": 18},
    "solana-mainnet": {"name": "Solana", "type": "solana", "symbol": "SOL", "decimals": 9},
}

EVM_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
SOL_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")


class AlchemyError(Exception):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


_B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"


def _is_solana_pubkey(address: str) -> bool:
    if not SOL_RE.match(address):
        return False
    n = 0
    for c in address:
        n = n * 58 + _B58.index(c)
    pad = len(address) - len(address.lstrip("1"))
    return pad + (n.bit_length() + 7) // 8 == 32


def detect_chain_type(address: str) -> str | None:
    if EVM_RE.match(address):
        return "evm"
    if _is_solana_pubkey(address):
        return "solana"
    return None


def _key() -> str:
    return os.environ["ALCHEMY_API_KEY"]


async def test_api_key(api_key: str) -> None:
    url = f"https://eth-mainnet.g.alchemy.com/v2/{api_key}"
    payload = {"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []}
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.post(url, json=payload)
    if resp.status_code in (401, 403):
        raise AlchemyError("chave recusada pela Alchemy.", 401)
    if resp.status_code >= 400:
        raise AlchemyError("não foi possível validar a chave agora.", 502)
    data = resp.json()
    if "error" in data:
        raise AlchemyError(data["error"].get("message", "chave inválida."), 401)


async def _request(method: str, url: str, *, json=None):
    for attempt in range(3):
        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.request(method, url, json=json)
        except httpx.RequestError:
            if attempt == 2:
                raise AlchemyError("Alchemy indisponível no momento. Tente novamente.")
            await asyncio.sleep(1 + random.random())
            continue
        if resp.status_code in (401, 403):
            raise AlchemyError("A chave da Alchemy foi recusada. Verifique a chave configurada.", 502)
        if resp.status_code == 429 or resp.status_code >= 500:
            if attempt < 2:
                await asyncio.sleep(2**attempt + random.random())
                continue
            raise AlchemyError("Limite de consultas da Alchemy atingido. Tente em instantes.", 429 if resp.status_code == 429 else 502)
        if resp.status_code >= 400:
            raise AlchemyError("A Alchemy recusou a consulta para este endereço/rede.", 502)
        try:
            return resp.json()
        except ValueError:
            raise AlchemyError("Resposta inválida da Alchemy.")
    raise AlchemyError("Falha ao consultar a Alchemy.")


def _hex_to_amount(raw_hex: str | None, decimals: int | None) -> tuple[int, Decimal | None]:
    try:
        raw = int(raw_hex, 16) if raw_hex else 0
    except (TypeError, ValueError):
        return 0, None
    if decimals is None:
        return raw, None
    return raw, Decimal(raw).scaleb(-decimals)


def _fmt(d: Decimal) -> str:
    s = format(d, "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s or "0"


def _parse_token(t: dict) -> dict | None:
    network = t.get("network")
    meta = t.get("tokenMetadata") or {}
    native = t.get("tokenAddress") is None
    symbol, decimals, name = meta.get("symbol"), meta.get("decimals"), meta.get("name")
    if native:
        info = NETWORKS.get(network, {})
        symbol = symbol or info.get("symbol")
        name = name or info.get("symbol")
        decimals = decimals if decimals is not None else info.get("decimals")
    raw, amount = _hex_to_amount(t.get("tokenBalance"), decimals)
    if raw == 0:
        return None
    price = None
    for p in t.get("tokenPrices") or []:
        if str(p.get("currency", "")).lower() == "usd":
            try:
                price = Decimal(str(p["value"]))
            except (InvalidOperation, KeyError):
                price = None
            break
    value = amount * price if (amount is not None and price is not None) else None
    return {
        "network": network,
        "native": native,
        "contract": t.get("tokenAddress"),
        "symbol": symbol,
        "name": name,
        "logo": meta.get("logo"),
        "decimals": decimals,
        "raw_balance": str(raw),
        "amount": _fmt(amount) if amount is not None else None,
        "price_usd": float(price) if price is not None else None,
        "value_usd": float(value) if value is not None else None,
    }


def _chunk_by_network_budget(items: list[dict], max_addresses: int = 3, max_networks: int = 20) -> list[list[dict]]:
    chunks, current, budget = [], [], 0
    for it in items:
        n = len(it["networks"])
        if current and (len(current) >= max_addresses or budget + n > max_networks):
            chunks.append(current)
            current, budget = [], 0
        current.append(it)
        budget += n
    if current:
        chunks.append(current)
    return chunks


async def fetch_assets_bulk(items: list[dict], on_chunk=None, concurrency: int = 5) -> None:
    url = f"{HOST}/data/v1/{_key()}/assets/tokens/by-address"
    sem = asyncio.Semaphore(concurrency)
    chunks = _chunk_by_network_budget(items)

    async def run(chunk):
        async with sem:
            try:
                data = await _request(
                    "POST",
                    url,
                    json={
                        "addresses": [{"address": it["address"], "networks": it["networks"]} for it in chunk],
                        "withMetadata": True,
                        "withPrices": True,
                        "includeNativeTokens": True,
                        "includeErc20Tokens": True,
                    },
                )
            except AlchemyError as e:
                result = {it["address"]: {"error": e.message} for it in chunk}
                if on_chunk:
                    await on_chunk(result)
                return
            d = data.get("data") or {}
            by_addr: dict[str, list] = {}
            for t in d.get("tokens") or []:
                by_addr.setdefault((t.get("address") or "").lower(), []).append(t)
            perrs = (data.get("error") or {}).get("partialErrors") or []
            result = {}
            for it in chunk:
                raw = by_addr.get(it["address"].lower(), [])
                tokens = [p for p in (_parse_token(t) for t in raw) if p]
                result[it["address"]] = {"tokens": tokens, "partial_errors": perrs, "error": None}
            if on_chunk:
                await on_chunk(result)

    await asyncio.gather(*(run(c) for c in chunks))


async def fetch_assets(address: str, networks: list[str]) -> dict:
    url = f"{HOST}/data/v1/{_key()}/assets/tokens/by-address"
    tokens, errors, page_key = [], [], None
    for _ in range(5):
        body = {
            "addresses": [{"address": address, "networks": networks}],
            "withMetadata": True,
            "withPrices": True,
            "includeNativeTokens": True,
            "includeErc20Tokens": True,
        }
        if page_key:
            body["pageKey"] = page_key
        data = await _request("POST", url, json=body)
        d = data.get("data") or {}
        for t in d.get("tokens") or []:
            parsed = _parse_token(t)
            if parsed:
                tokens.append(parsed)
        errors += (data.get("error") or {}).get("partialErrors") or []
        page_key = d.get("pageKey")
        if not page_key:
            break
    return {"tokens": tokens, "partial_errors": errors, "truncated": bool(page_key)}


def _parse_transfer(t: dict, wallet: str) -> dict:
    fungible = t.get("fungible") or {}
    value = None
    if fungible.get("rawValue") is not None and fungible.get("decimals") is not None:
        _, amt = _hex_to_amount(fungible["rawValue"], fungible["decimals"])
        value = _fmt(amt) if amt is not None else None
    frm, to = (t.get("from") or "").lower(), (t.get("to") or "").lower()
    w = wallet.lower()
    direction = "self" if frm == w and to == w else "out" if frm == w else "in" if to == w else "other"
    return {
        "network": t.get("network"),
        "category": t.get("category"),
        "hash": t.get("hash"),
        "timestamp": t.get("blockTimestamp"),
        "from": t.get("from"),
        "to": t.get("to"),
        "direction": direction,
        "asset": fungible.get("asset") or t.get("asset"),
        "value": value,
        "contract": t.get("contractAddress"),
        "token_id": t.get("tokenId"),
    }


async def fetch_evm_transfers(address: str, networks: list[str], page_key: str | None, limit: int) -> dict:
    url = f"{HOST}/data/v1/{_key()}/transfers/by-address"
    body = {
        "address": address,
        "networks": networks,
        "category": ["external", "erc20", "erc721", "erc1155"],
        "order": "desc",
        "maxCount": limit,
    }
    if page_key:
        body["pageKey"] = page_key
    data = await _request("POST", url, json=body)
    return {
        "transfers": [_parse_transfer(t, address) for t in data.get("transfers") or []],
        "partial_errors": (data.get("error") or {}).get("partialErrors") or [],
        "next_page": data.get("pageKey"),
    }


async def fetch_solana_signatures(address: str, page_key: str | None, limit: int) -> dict:
    cfg = {"transactionDetails": "signatures", "sortOrder": "desc", "limit": limit}
    if page_key:
        cfg["paginationToken"] = page_key
    payload = {"jsonrpc": "2.0", "id": 1, "method": "getTransactionsForAddress", "params": [address, cfg]}
    data = await _request("POST", f"{SOLANA_RPC}/v2/{_key()}", json=payload)
    if data.get("error"):
        raise AlchemyError("A Alchemy recusou a consulta de histórico Solana.")
    res = data.get("result") or {}
    items = [
        {
            "network": "solana-mainnet",
            "category": "transaction",
            "hash": x.get("signature"),
            "timestamp": datetime.fromtimestamp(x["blockTime"], tz=timezone.utc).isoformat() if x.get("blockTime") else None,
            "status": "failed" if x.get("err") else "success",
        }
        for x in res.get("data") or []
    ]
    return {"transfers": items, "partial_errors": [], "next_page": res.get("paginationToken")}
