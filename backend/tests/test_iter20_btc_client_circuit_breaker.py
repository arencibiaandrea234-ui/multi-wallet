# Unit tests (no network): dedicated BTC httpx client + blockchain.info circuit breaker in fetch_bitcoin_balances_bulk.
import asyncio
import os
import sys
import time
from decimal import Decimal

import httpx
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import alchemy  # noqa: E402


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _reset_clients(monkeypatch):
    # fresh clients per test (asyncio.run creates new loops)
    monkeypatch.setattr(alchemy, "_client", None)
    monkeypatch.setattr(alchemy, "_btc_client", None)

    async def fake_prices(symbols, api_key):
        return {s: Decimal("50000") for s in symbols}
    monkeypatch.setattr(alchemy, "_fetch_prices_by_symbol", fake_prices)
    yield


def fake_addrs(n):
    return [f"bc1qfake{i:06d}" for i in range(n)]


# --- Point 1: separate clients and timeouts
def test_btc_client_separate_from_alchemy_client():
    async def go():
        a = alchemy._get_client()
        b = alchemy._get_btc_client()
        assert isinstance(a, httpx.AsyncClient) and isinstance(b, httpx.AsyncClient)
        assert a is not b
        assert alchemy._get_client() is a and alchemy._get_btc_client() is b  # cached singletons
        assert a.timeout.read == 25 and a.timeout.connect == 25
        assert b.timeout.read == 8 and b.timeout.connect == 5 and b.timeout.pool == 8 and b.timeout.write == 8
        await a.aclose(); await b.aclose()
    run(go())


def test_btc_functions_use_btc_client_not_alchemy_client(monkeypatch):
    used = []

    class FakeClient:
        def __init__(self, name): self.name = name
        async def get(self, url, **kw):
            used.append((self.name, url))
            return httpx.Response(200, json={"chain_stats": {"funded_txo_sum": 0, "spent_txo_sum": 0}},
                                  request=httpx.Request("GET", url))
        async def post(self, url, **kw):
            used.append((self.name, url))
            return httpx.Response(200, json={}, request=httpx.Request("POST", url))
    monkeypatch.setattr(alchemy, "_get_btc_client", lambda: FakeClient("btc"))
    monkeypatch.setattr(alchemy, "_get_client", lambda: FakeClient("alchemy"))

    async def go():
        await alchemy._fetch_btc_balances_batch(["bc1qa", "bc1qb"])
        await alchemy.fetch_bitcoin_balance("bc1qa", "k", btc_price=Decimal(1))
        await alchemy.fetch_tron_balance("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t", "k", trx_price=Decimal(1))
    run(go())
    btc_urls = [u for n, u in used if n == "btc"]
    alch_urls = [u for n, u in used if n == "alchemy"]
    assert any("blockchain.info" in u for u in btc_urls)
    assert any("blockstream.info" in u or "mempool.space" in u for u in btc_urls)
    assert all("alchemy.com" not in u for u in btc_urls)
    assert alch_urls and all("tron-mainnet.g.alchemy.com" in u for u in alch_urls)


# --- Point 2: batch always fails, fast fallback
def test_circuit_breaker_all_batches_fail(monkeypatch):
    calls = {"batch": 0, "single": 0}

    async def batch_none(addrs):
        calls["batch"] += 1
        return None

    async def fast_single(address, api_key, btc_price=None, providers=None):
        calls["single"] += 1
        return {"tokens": [], "partial_errors": [], "error": None}
    monkeypatch.setattr(alchemy, "_fetch_btc_balances_batch", batch_none)
    monkeypatch.setattr(alchemy, "fetch_bitcoin_balance", fast_single)

    addrs = fake_addrs(560)  # 7 batches of 80
    seen = []

    async def on_result(a, r):
        seen.append(a)

    t0 = time.monotonic()
    run(alchemy.fetch_bitcoin_balances_bulk(addrs, "k", on_result))
    dt = time.monotonic() - t0
    assert dt < 3, dt
    assert len(seen) == len(addrs) and set(seen) == set(addrs)  # no skip / dup
    assert calls["single"] == 560
    n_batches = 7
    print(f"batch calls={calls['batch']} / {n_batches}, elapsed={dt:.2f}s")
    assert calls["batch"] < n_batches


# --- Point 3: slow first 3 batch calls, then valid
def test_circuit_breaker_slow_failures(monkeypatch):
    calls = {"batch": 0}
    valid_addrs = set()

    async def batch_slow(addrs):
        calls["batch"] += 1
        n = calls["batch"]
        if n <= 3:
            await asyncio.sleep(2)
            return None
        valid_addrs.update(addrs)
        return {a: 1000 for a in addrs}

    async def fast_single(address, api_key, btc_price=None, providers=None):
        return {"tokens": [], "partial_errors": [], "error": None}
    monkeypatch.setattr(alchemy, "_fetch_btc_balances_batch", batch_slow)
    monkeypatch.setattr(alchemy, "fetch_bitcoin_balance", fast_single)

    addrs = fake_addrs(560)
    seen = []

    async def on_result(a, r):
        seen.append(a)

    t0 = time.monotonic()
    run(alchemy.fetch_bitcoin_balances_bulk(addrs, "k", on_result))
    dt = time.monotonic() - t0
    print(f"slow scenario: batch calls={calls['batch']}, elapsed={dt:.2f}s")
    assert dt < 5, dt  # not 7*2s
    assert len(seen) == len(addrs) and set(seen) == set(addrs)


def test_circuit_breaker_all_slow_failures(monkeypatch):
    # every batch call slow (simulating 8s timeout shortened to 1s) and failing -> must trip, not wait every batch
    calls = {"batch": 0}

    async def batch_slow(addrs):
        calls["batch"] += 1
        await asyncio.sleep(1)
        return None

    async def fast_single(address, api_key, btc_price=None, providers=None):
        return {"tokens": [], "partial_errors": [], "error": None}
    monkeypatch.setattr(alchemy, "_fetch_btc_balances_batch", batch_slow)
    monkeypatch.setattr(alchemy, "fetch_bitcoin_balance", fast_single)

    addrs = fake_addrs(80 * 20)  # 20 batches
    seen = []

    async def on_result(a, r):
        seen.append(a)

    t0 = time.monotonic()
    run(alchemy.fetch_bitcoin_balances_bulk(addrs, "k", on_result))
    dt = time.monotonic() - t0
    print(f"all-slow: batch calls={calls['batch']}/20 elapsed={dt:.2f}s")
    assert calls["batch"] <= 4
    assert dt < 2.5
    assert len(seen) == len(addrs) and len(set(seen)) == len(addrs)


def test_batch_success_no_fallback_and_on_batch(monkeypatch):
    calls = {"single": 0}

    async def batch_ok(addrs):
        return {a: (100_000_000 if i == 0 else 0) for i, a in enumerate(addrs)}

    async def fast_single(*a, **k):
        calls["single"] += 1
        return {"tokens": [], "partial_errors": [], "error": None}
    monkeypatch.setattr(alchemy, "_fetch_btc_balances_batch", batch_ok)
    monkeypatch.setattr(alchemy, "fetch_bitcoin_balance", fast_single)
    got = {}

    async def on_batch(out):
        got.update(out)

    async def on_result(a, r):
        raise AssertionError("on_result should not be used when on_batch given and batch ok")
    addrs = fake_addrs(200)
    run(alchemy.fetch_bitcoin_balances_bulk(addrs, "k", on_result, on_batch=on_batch))
    assert calls["single"] == 0 and set(got) == set(addrs)
    tok = got[addrs[0]]["tokens"][0]
    assert tok["symbol"] == "BTC" and tok["amount"] in ("1", "1.0", "1.00000000") or Decimal(tok["amount"]) == 1
    assert tok["value_usd"] == 50000.0


def test_fallback_concurrency_and_backoff(monkeypatch):
    # single lookups each 0.2s, 120 fallback addresses at concurrency 12 -> ~2s (would be ~8s at 3)
    async def batch_none(addrs):
        return None
    active = {"cur": 0, "max": 0}

    async def slow_single(*a, **k):
        active["cur"] += 1
        active["max"] = max(active["max"], active["cur"])
        await asyncio.sleep(0.2)
        active["cur"] -= 1
        return {"tokens": [], "partial_errors": [], "error": None}
    monkeypatch.setattr(alchemy, "_fetch_btc_balances_batch", batch_none)
    monkeypatch.setattr(alchemy, "fetch_bitcoin_balance", slow_single)
    seen = []

    async def on_result(a, r):
        seen.append(a)
    t0 = time.monotonic()
    run(alchemy.fetch_bitcoin_balances_bulk(fake_addrs(120), "k", on_result))
    dt = time.monotonic() - t0
    assert active["max"] == 12
    assert dt < 3.5, dt
    assert len(seen) == 120


def test_fetch_bitcoin_balance_retry_backoff_short(monkeypatch):
    sleeps = []
    real_sleep = asyncio.sleep

    async def rec_sleep(s):
        sleeps.append(s)
        await real_sleep(0)

    class FailClient:
        async def get(self, url, **kw):
            raise httpx.ConnectError("down", request=httpx.Request("GET", url))
    monkeypatch.setattr(alchemy, "_get_btc_client", lambda: FailClient())
    monkeypatch.setattr(alchemy.asyncio, "sleep", rec_sleep)
    with pytest.raises(alchemy.AlchemyError):
        run(alchemy.fetch_bitcoin_balance("bc1qx", "k"))
    assert len(sleeps) == 1 and 0.5 <= sleeps[0] <= 1.5


# --- Point 4: smoke - other functions import/construct
def test_smoke_other_functions(monkeypatch):
    import inspect
    for fn in ("fetch_tron_balance", "fetch_tron_balances_bulk", "fetch_assets_bulk", "fetch_assets", "test_api_key",
               "fetch_evm_transfers", "fetch_solana_signatures", "detect_chain_type"):
        assert hasattr(alchemy, fn)
    assert inspect.iscoroutinefunction(alchemy.fetch_assets_bulk)
    assert alchemy.detect_chain_type("TR7NHqjeKQxGTCi8q8ZY4pL8otSzgjLj6t") == "tron"
    assert alchemy.detect_chain_type("0x" + "a" * 40) == "evm"

    # fetch_assets_bulk with mocked _request
    async def fake_request(method, url, json=None):
        return {"data": {"tokens": [], "pageKey": None}}
    monkeypatch.setattr(alchemy, "_request", fake_request)
    chunks = []

    async def on_chunk(*a):
        chunks.append(a)
    items = [{"address": "0x" + "a" * 40, "networks": ["eth-mainnet"]}]
    try:
        run(alchemy.fetch_assets_bulk(items, "k", on_chunk=on_chunk))
    except Exception as e:
        pytest.fail(f"fetch_assets_bulk raised {e!r}")

    # test_api_key with mocked AsyncClient transport
    def handler(req):
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": 1, "result": "0x1"})
    orig = httpx.AsyncClient

    class MockClient(orig):
        def __init__(self, *a, **k):
            k["transport"] = httpx.MockTransport(handler)
            super().__init__(*a, **k)
    monkeypatch.setattr(alchemy.httpx, "AsyncClient", MockClient)
    run(alchemy.test_api_key("k"))
