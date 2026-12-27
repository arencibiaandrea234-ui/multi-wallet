import asyncio
import time
from contextlib import asynccontextmanager
import os
import random
import re
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation

import base58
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
    "solana-mainnet": {"name": "Solana", "type": "solana", "symbol": "SOL", "decimals": 9},
    "tron-mainnet": {"name": "TRON", "type": "tron", "symbol": "TRX", "decimals": 6},
    "bitcoin-mainnet": {"name": "Bitcoin", "type": "bitcoin", "symbol": "BTC", "decimals": 8},
}

EVM_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
SOL_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
TRON_RE = re.compile(r"^T[1-9A-HJ-NP-Za-km-z]{33}$")
BTC_BECH32_RE = re.compile(r"^bc1[a-z0-9]{25,90}$")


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


_BECH32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


def _bech32_polymod(values: list[int]) -> int:
    gen = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for v in values:
        top = chk >> 25
        chk = ((chk & 0x1FFFFFF) << 5) ^ v
        for i in range(5):
            if (top >> i) & 1:
                chk ^= gen[i]
    return chk


def _is_valid_bech32_btc(address: str) -> bool:
    if not BTC_BECH32_RE.match(address) or address != address.lower():
        return False
    data = address[3:]
    if any(c not in _BECH32 for c in data):
        return False
    values = [ord(c) >> 5 for c in "bc"] + [0] + [ord(c) & 31 for c in "bc"] + [_BECH32.index(c) for c in data]
    const = _bech32_polymod(values)
    return const == 1 or const == 0x2BC830A3


def detect_chain_type(address: str) -> str | None:
    if EVM_RE.match(address):
        return "evm"
    if _is_valid_bech32_btc(address):
        return "bitcoin"
    if TRON_RE.match(address):
        try:
            decoded = base58.b58decode_check(address)
            if len(decoded) == 21 and decoded[0] == 0x41:
                return "tron"
        except ValueError:
            pass
    if address[:1] in ("1", "3"):
        try:
            decoded = base58.b58decode_check(address)
            if len(decoded) == 21 and decoded[0] in (0x00, 0x05):
                return "bitcoin"
        except ValueError:
            pass
    if _is_solana_pubkey(address):
        return "solana"
    return None


_client: httpx.AsyncClient | None = None
_cooldown_until = 0.0  # shared by every request: after a 429 everybody backs off together


def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(timeout=25, limits=httpx.Limits(max_connections=80, max_keepalive_connections=40, keepalive_expiry=60))
    return _client


@asynccontextmanager
async def _shared(*_args, **_kwargs):
    yield _get_client()


async def _wait_cooldown() -> None:
    delay = _cooldown_until - time.monotonic()
    if delay > 0:
        await asyncio.sleep(delay + random.random() * 0.5)


def _start_cooldown(seconds: float) -> None:
    global _cooldown_until
    _cooldown_until = max(_cooldown_until, time.monotonic() + seconds)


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
    attempts = 6
    for attempt in range(attempts):
        await _wait_cooldown()
        try:
            resp = await _get_client().request(method, url, json=json)
        except httpx.RequestError:
            if attempt == attempts - 1:
                raise AlchemyError("Alchemy indisponível no momento. Tente novamente.")
            await asyncio.sleep(min(20, 1.5 * 2**attempt) * (0.5 + random.random()))
            continue
        if resp.status_code in (401, 403):
            raise AlchemyError("A chave da Alchemy foi recusada. Verifique a chave configurada.", 502)
        if resp.status_code == 429 or resp.status_code >= 500:
            if resp.status_code == 429:
                try:
                    wait = float(resp.headers.get("retry-after", 0))
                except ValueError:
                    wait = 0
                _start_cooldown(min(max(wait, min(8, 1.0 * 2**attempt)), 30))
            if attempt < attempts - 1:
                if resp.status_code != 429:
                    await asyncio.sleep(min(20, 1.5 * 2**attempt) * (0.5 + random.random()))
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


async def fetch_assets_bulk(items: list[dict], api_key: str, on_chunk=None, concurrency: int = 10, pause_event: asyncio.Event | None = None) -> None:
    url = f"{HOST}/data/v1/{api_key}/assets/tokens/by-address"
    sem = asyncio.Semaphore(concurrency)
    chunks = _chunk_by_network_budget(items)

    async def run(chunk):
        async with sem:
            if pause_event is not None:
                await pause_event.wait()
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


async def fetch_assets(address: str, networks: list[str], api_key: str) -> dict:
    url = f"{HOST}/data/v1/{api_key}/assets/tokens/by-address"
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


async def fetch_evm_transfers(address: str, networks: list[str], page_key: str | None, limit: int, api_key: str) -> dict:
    url = f"{HOST}/data/v1/{api_key}/transfers/by-address"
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


async def fetch_solana_signatures(address: str, page_key: str | None, limit: int, api_key: str) -> dict:
    cfg = {"transactionDetails": "signatures", "sortOrder": "desc", "limit": limit}
    if page_key:
        cfg["paginationToken"] = page_key
    payload = {"jsonrpc": "2.0", "id": 1, "method": "getTransactionsForAddress", "params": [address, cfg]}
    data = await _request("POST", f"{SOLANA_RPC}/v2/{api_key}", json=payload)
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


async def _fetch_prices_by_symbol(symbols: list[str], api_key: str) -> dict[str, Decimal]:
    url = f"{HOST}/prices/v1/{api_key}/tokens/by-symbol?" + "&".join(f"symbols={s}" for s in symbols)
    try:
        data = await _request("GET", url)
    except AlchemyError:
        return {}
    out: dict[str, Decimal] = {}
    for item in data.get("data") or []:
        for p in item.get("prices") or []:
            if str(p.get("currency", "")).lower() == "usd":
                try:
                    out[item["symbol"]] = Decimal(str(p["value"]))
                except (InvalidOperation, KeyError):
                    pass
                break
    return out


# USDT/USDC on TRON: well-known TRC-20 contracts, hardcoded (no unified Portfolio API for TRON).
TRON_TOKENS = [("USDT", "TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t", 6), ("USDC", "TEkxiTehnzSmSe2XqrBj4w32RUN966rdz8", 6)]


def _tron_trigger_param(address: str) -> str:
    return base58.b58decode_check(address)[1:].hex().rjust(64, "0")


async def fetch_tron_balance(address: str, api_key: str, trx_price: Decimal | None = None) -> dict:
    base_url = f"https://tron-mainnet.g.alchemy.com/v2/{api_key}"
    async with _shared() as client:
        try:
            acc_resp = await client.post(f"{base_url}/wallet/getaccount", json={"address": address, "visible": True})
        except httpx.RequestError:
            raise AlchemyError("Não foi possível consultar o saldo de TRON agora.", 502)
        if acc_resp.status_code in (401, 403):
            raise AlchemyError("A chave da Alchemy foi recusada para TRON.", 502)
        try:
            acc = acc_resp.json() if acc_resp.status_code < 400 else {}
        except ValueError:
            acc = {}
        trx_raw = int(acc.get("balance") or 0)
        if trx_price is None:
            prices = await _fetch_prices_by_symbol(["TRX"], api_key)
            trx_price = prices.get("TRX")
        trx_amount = Decimal(trx_raw).scaleb(-6)
        tokens = [{
            "network": "tron-mainnet", "native": True, "contract": None, "symbol": "TRX", "name": "TRX",
            "logo": None, "decimals": 6, "raw_balance": str(trx_raw), "amount": _fmt(trx_amount),
            "price_usd": float(trx_price) if trx_price is not None else None,
            "value_usd": float(trx_amount * trx_price) if trx_price is not None else None,
        }] if trx_raw > 0 else []
        param = _tron_trigger_param(address)
        for symbol, contract, decimals in TRON_TOKENS:
            try:
                resp = await client.post(f"{base_url}/wallet/triggerconstantcontract", json={
                    "owner_address": address, "contract_address": contract,
                    "function_selector": "balanceOf(address)", "parameter": param, "visible": True,
                })
                data = resp.json() if resp.status_code < 400 else {}
            except httpx.RequestError:
                continue
            hexval = (data.get("constant_result") or [None])[0]
            if not hexval:
                continue
            raw = int(hexval, 16)
            if raw == 0:
                continue
            amount = Decimal(raw).scaleb(-decimals)
            tokens.append({
                "network": "tron-mainnet", "native": False, "contract": contract, "symbol": symbol, "name": symbol,
                "logo": None, "decimals": decimals, "raw_balance": str(raw), "amount": _fmt(amount),
                "price_usd": 1.0, "value_usd": float(amount),
            })
    return {"tokens": tokens, "partial_errors": [], "error": None}


async def fetch_tron_balances_bulk(addresses: list[str], api_key: str, on_result, concurrency: int = 8, pause_event: asyncio.Event | None = None) -> None:
    prices = await _fetch_prices_by_symbol(["TRX"], api_key)
    trx_price = prices.get("TRX")
    sem = asyncio.Semaphore(concurrency)

    async def run(addr):
        async with sem:
            if pause_event is not None:
                await pause_event.wait()
            try:
                res = await fetch_tron_balance(addr, api_key, trx_price=trx_price)
            except AlchemyError as e:
                res = {"error": e.message}
            except Exception:
                res = {"error": "Falha inesperada ao consultar TRON."}
            await on_result(addr, res)

    await asyncio.gather(*(run(a) for a in addresses))


# No key needed: free public Bitcoin indexers, used because Alchemy's UTXO API needs a paid plan.
# Kept on their own HTTP client/pool and a short timeout: if these public services are slow or
# blocked from a given host, they must never starve the Alchemy client's connection pool.
BTC_PUBLIC_APIS = ["https://blockstream.info/api", "https://mempool.space/api"]
BTC_BATCH_SIZE = 80
BTC_TIMEOUT = httpx.Timeout(8.0, connect=5.0)

_btc_client: httpx.AsyncClient | None = None


def _get_btc_client() -> httpx.AsyncClient:
    global _btc_client
    if _btc_client is None or _btc_client.is_closed:
        _btc_client = httpx.AsyncClient(timeout=BTC_TIMEOUT, limits=httpx.Limits(max_connections=40, max_keepalive_connections=20))
    return _btc_client


async def _fetch_btc_balances_batch(addresses: list[str]) -> dict[str, int] | None:
    # One request covers up to BTC_BATCH_SIZE addresses instead of one request per address.
    url = "https://blockchain.info/balance?active=" + "|".join(addresses) + "&cors=true"
    try:
        r = await _get_btc_client().get(url)
        if r.status_code != 200:
            return None
        data = r.json()
    except (httpx.HTTPError, ValueError):
        return None
    out = {}
    for addr in addresses:
        entry = data.get(addr)
        out[addr] = int(entry["final_balance"]) if entry and entry.get("final_balance") is not None else 0
    return out


async def fetch_bitcoin_balance(address: str, api_key: str, btc_price: Decimal | None = None, providers: list[str] | None = None) -> dict:
    data = None
    client = _get_btc_client()
    for attempt in range(2):
        for base_url in providers or BTC_PUBLIC_APIS:
            try:
                r = await client.get(f"{base_url}/address/{address}")
                if r.status_code == 200:
                    data = r.json()
                    break
            except (httpx.HTTPError, ValueError):
                continue
        if data is not None:
            break
        if attempt == 0:
            await asyncio.sleep(0.5 + random.random())
    if data is None:
        raise AlchemyError("Não foi possível consultar o saldo de Bitcoin agora (serviço público indisponível).", 502)
    stats = data.get("chain_stats", {})
    raw = max(0, (stats.get("funded_txo_sum") or 0) - (stats.get("spent_txo_sum") or 0))
    amount = Decimal(raw).scaleb(-8)
    tokens = []

    if raw > 0:
        if btc_price is None:
            prices = await _fetch_prices_by_symbol(["BTC"], api_key)
            btc_price = prices.get("BTC")
        price = btc_price
        tokens.append({
            "network": "bitcoin-mainnet", "native": True, "contract": None, "symbol": "BTC", "name": "BTC",
            "logo": None, "decimals": 8, "raw_balance": str(raw), "amount": _fmt(amount),
            "price_usd": float(price) if price is not None else None,
            "value_usd": float(amount * price) if price is not None else None,
        })
    return {"tokens": tokens, "partial_errors": [], "error": None}


def _btc_token_from_raw(raw: int, btc_price: Decimal | None) -> dict:
    amount = Decimal(raw).scaleb(-8)
    return {
        "network": "bitcoin-mainnet", "native": True, "contract": None, "symbol": "BTC", "name": "BTC",
        "logo": None, "decimals": 8, "raw_balance": str(raw), "amount": _fmt(amount),
        "price_usd": float(btc_price) if btc_price is not None else None,
        "value_usd": float(amount * btc_price) if btc_price is not None else None,
    }


async def fetch_bitcoin_balances_bulk(addresses: list[str], api_key: str, on_result, concurrency: int = 12, pause_event: asyncio.Event | None = None, on_batch=None) -> None:
    # First try batching through blockchain.info (1 call covers up to BTC_BATCH_SIZE addresses).
    # Addresses it couldn't resolve fall back to the per-address esplora lookup (blockstream/mempool, with retry).
    prices = await _fetch_prices_by_symbol(["BTC"], api_key)
    btc_price = prices.get("BTC")
    batches = [addresses[i:i + BTC_BATCH_SIZE] for i in range(0, len(addresses), BTC_BATCH_SIZE)]
    batch_sem = asyncio.Semaphore(4)
    fallback: list[str] = []
    # If blockchain.info is blocked/unreachable from this host, stop hammering it after a few
    # misses in a row and send the rest straight to the (faster, per-address) fallback below.
    batch_state = {"consecutive_fails": 0, "disabled": False}
    BATCH_FAIL_LIMIT = 3

    async def run_batch(batch):
        if batch_state["disabled"]:
            fallback.extend(batch)
            return
        async with batch_sem:
            if pause_event is not None:
                await pause_event.wait()
            if batch_state["disabled"]:
                fallback.extend(batch)
                return
            result = await _fetch_btc_balances_batch(batch)
        if result is None:
            batch_state["consecutive_fails"] += 1
            if batch_state["consecutive_fails"] >= BATCH_FAIL_LIMIT:
                batch_state["disabled"] = True
            fallback.extend(batch)
            return
        batch_state["consecutive_fails"] = 0
        out = {}
        for addr in batch:
            raw = result.get(addr, 0)
            tokens = [_btc_token_from_raw(raw, btc_price)] if raw > 0 else []
            out[addr] = {"tokens": tokens, "partial_errors": [], "error": None}
        if on_batch:
            await on_batch(out)
        else:
            for addr, res in out.items():
                await on_result(addr, res)

    await asyncio.gather(*(run_batch(b) for b in batches))

    sem = asyncio.Semaphore(concurrency)

    async def run_single(addr, idx):
        providers = BTC_PUBLIC_APIS if idx % 2 == 0 else list(reversed(BTC_PUBLIC_APIS))
        async with sem:
            if pause_event is not None:
                await pause_event.wait()
            try:
                res = await fetch_bitcoin_balance(addr, api_key, btc_price=btc_price, providers=providers)
            except AlchemyError as e:
                res = {"error": e.message}
            except Exception:
                res = {"error": "Falha inesperada ao consultar Bitcoin."}
            await on_result(addr, res)

    await asyncio.gather(*(run_single(a, i) for i, a in enumerate(fallback)))
