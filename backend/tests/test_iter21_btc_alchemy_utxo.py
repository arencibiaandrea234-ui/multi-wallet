# Unit tests (no network): Bitcoin balance via Alchemy UTXO API (fetch_bitcoin_balance / fetch_bitcoin_balances_bulk)
# plus server._scan_wallets bitcoin integration with a fake db.
import asyncio
import os
import sys
from decimal import Decimal

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import alchemy  # noqa: E402

VALID = "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"


def run(coro):
    return asyncio.run(coro)


class FakeResp:
    def __init__(self, status, body=None, headers=None, raw=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self._raw = raw

    def json(self):
        if self._raw is not None:
            raise ValueError("bad json")
        return self._body


class FakeClient:
    def __init__(self, responder):
        self.responder = responder
        self.calls = []
        self.is_closed = False

    async def request(self, method, url, json=None):
        self.calls.append((method, url))
        return self.responder(method, url, len(self.calls))


@pytest.fixture(autouse=True)
def _setup(monkeypatch):
    monkeypatch.setattr(alchemy, "_cooldown_until", 0.0)

    async def fake_prices(symbols, api_key):
        return {s: Decimal("50000") for s in symbols}
    monkeypatch.setattr(alchemy, "_fetch_prices_by_symbol", fake_prices)

    async def nosleep(*_a, **_k):
        return None
    monkeypatch.setattr(alchemy.asyncio, "sleep", nosleep)
    yield


def install(monkeypatch, responder):
    c = FakeClient(responder)
    monkeypatch.setattr(alchemy, "_get_client", lambda: c)
    return c


# --- single fetch
def test_funded_address(monkeypatch):
    c = install(monkeypatch, lambda m, u, n: FakeResp(200, {"balance": "150000000"}))
    res = run(alchemy.fetch_bitcoin_balance(VALID, "KEY", btc_price=Decimal("60000")))
    assert res["error"] is None and len(res["tokens"]) == 1
    t = res["tokens"][0]
    assert t["symbol"] == "BTC" and t["amount"] == "1.5" and t["value_usd"] == 90000.0 and t["raw_balance"] == "150000000"
    assert c.calls[0] == ("GET", f"https://bitcoin-mainnet.g.alchemy.com/v2/KEY/api/v2/address/{VALID}?details=basic&pageSize=1")


def test_funded_address_price_fetched_when_none(monkeypatch):
    install(monkeypatch, lambda m, u, n: FakeResp(200, {"balance": "100000000"}))
    res = run(alchemy.fetch_bitcoin_balance(VALID, "KEY"))
    assert res["tokens"][0]["value_usd"] == 50000.0


def test_not_found_404_is_empty(monkeypatch):
    install(monkeypatch, lambda m, u, n: FakeResp(404, {"error": "not found"}))
    res = run(alchemy.fetch_bitcoin_balance(VALID, "KEY"))
    assert res == {"tokens": [], "partial_errors": [], "error": None}


def test_404_non_json_is_empty(monkeypatch):
    install(monkeypatch, lambda m, u, n: FakeResp(404, raw=True))
    assert run(alchemy.fetch_bitcoin_balance(VALID, "KEY"))["tokens"] == []


def test_429_then_200_retries(monkeypatch):
    c = install(monkeypatch, lambda m, u, n: FakeResp(429, {"error": "x"}) if n == 1 else FakeResp(200, {"balance": "1000"}))
    res = run(alchemy.fetch_bitcoin_balance(VALID, "KEY", btc_price=Decimal("1")))
    assert len(c.calls) == 2 and res["tokens"][0]["raw_balance"] == "1000"


def test_429_always_raises_limit(monkeypatch):
    install(monkeypatch, lambda m, u, n: FakeResp(429, {"error": {"message": "Monthly capacity limit exceeded"}}))
    with pytest.raises(alchemy.AlchemyError) as e:
        run(alchemy.fetch_bitcoin_balance(VALID, "KEY"))
    assert e.value.status == 429 and "Limite de consultas" in e.value.message


def test_401_raises(monkeypatch):
    install(monkeypatch, lambda m, u, n: FakeResp(401, {}))
    with pytest.raises(alchemy.AlchemyError):
        run(alchemy.fetch_bitcoin_balance(VALID, "KEY"))


@pytest.mark.parametrize("body", [{}, {"balance": None}, {"balance": "abc"}, {"balance": "-5"}, {"balance": 12.5}])
def test_malformed_balance(monkeypatch, body):
    install(monkeypatch, lambda m, u, n: FakeResp(200, body))
    res = run(alchemy.fetch_bitcoin_balance(VALID, "KEY"))
    assert res["error"] is None
    assert isinstance(res["tokens"], list)


def test_non_dict_json_body(monkeypatch):
    # e.g. a list response: does not crash the single-call path?
    install(monkeypatch, lambda m, u, n: FakeResp(200, ["unexpected"]))
    try:
        res = run(alchemy.fetch_bitcoin_balance(VALID, "KEY"))
        ok = res["tokens"] == []
    except AttributeError:
        ok = False
    assert ok, "non-dict JSON body raises AttributeError (uncaught -> 500 in /assets single path)"


# --- bulk
def test_bulk_on_result_once_per_address_and_concurrency(monkeypatch):
    state = {"inflight": 0, "max": 0}

    async def fake_fetch(addr, api_key, btc_price=None):
        state["inflight"] += 1
        state["max"] = max(state["max"], state["inflight"])
        await _orig_sleep(0.01)
        state["inflight"] -= 1
        if addr.endswith("err"):
            raise alchemy.AlchemyError("boom")
        if addr.endswith("crash"):
            raise RuntimeError("x")
        return {"tokens": [], "partial_errors": [], "error": None, "price": btc_price}

    monkeypatch.setattr(alchemy, "fetch_bitcoin_balance", fake_fetch)
    addrs = [f"a{i}" for i in range(23)] + ["x_err", "y_crash"]
    got = []

    async def on_result(addr, res):
        got.append((addr, res))

    run(alchemy.fetch_bitcoin_balances_bulk(addrs, "KEY", on_result, concurrency=4))
    assert sorted(a for a, _ in got) == sorted(addrs)
    assert 1 < state["max"] <= 4
    d = dict(got)
    assert d["x_err"] == {"error": "boom"}
    assert d["y_crash"]["error"] == "Falha inesperada ao consultar Bitcoin."
    assert d["a0"]["price"] == Decimal("50000")


_orig_sleep = asyncio.sleep


def test_bulk_respects_pause_event(monkeypatch):
    calls = []

    async def fake_fetch(addr, api_key, btc_price=None):
        calls.append(addr)
        return {"tokens": [], "partial_errors": [], "error": None}
    monkeypatch.setattr(alchemy, "fetch_bitcoin_balance", fake_fetch)

    async def go():
        ev = asyncio.Event()
        ev.clear()
        got = []

        async def on_result(a, r):
            got.append(a)
        task = asyncio.create_task(alchemy.fetch_bitcoin_balances_bulk(["a", "b", "c"], "KEY", on_result, pause_event=ev))
        await _orig_sleep(0.1)
        assert calls == [] and got == []
        ev.set()
        await asyncio.wait_for(task, 2)
        assert sorted(got) == ["a", "b", "c"]
    run(go())


def test_bulk_end_to_end_with_fake_http(monkeypatch):
    def responder(m, u, n):
        if "funded" in u:
            return FakeResp(200, {"balance": "150000000"})
        return FakeResp(404, {"error": "not found"})
    install(monkeypatch, responder)
    got = {}

    async def on_result(a, r):
        got[a] = r
    run(alchemy.fetch_bitcoin_balances_bulk(["funded1", "empty1"], "KEY", on_result))
    assert got["funded1"]["tokens"][0]["value_usd"] == 75000.0
    assert got["empty1"]["tokens"] == [] and got["empty1"]["error"] is None


def test_removed_names_absent():
    for n in ("BTC_PUBLIC_APIS", "_get_btc_client", "_fetch_btc_balances_batch", "_btc_client"):
        assert not hasattr(alchemy, n), n


# --- server integration: _scan_wallets with bitcoin wallets (fake db)
class FakeColl:
    def __init__(self):
        self.ops = []

    async def bulk_write(self, ops, ordered=False):
        self.ops.extend(ops)

    async def update_one(self, *a, **k):
        self.ops.append(("update_one", a))

    async def find_one(self, *a, **k):
        return {"id": "j"}


class FakeDB:
    def __init__(self):
        self.wallets, self.asset_cache, self.import_jobs = FakeColl(), FakeColl(), FakeColl()


def test_scan_wallets_bitcoin_db_writes(monkeypatch):
    try:
        import server
    except Exception as e:  # pragma: no cover
        pytest.skip(f"server import failed: {e}")
    fdb = FakeDB()
    monkeypatch.setattr(server, "db", fdb)

    def responder(m, u, n):
        if "funded" in u:
            return FakeResp(200, {"balance": "150000000"})
        return FakeResp(404, {"error": "not found"})
    install(monkeypatch, responder)
    wallets = [
        {"id": "w1", "address": "funded1", "chain_type": "bitcoin", "networks": ["bitcoin-mainnet"]},
        {"id": "w2", "address": "empty1", "chain_type": "bitcoin", "networks": ["bitcoin-mainnet"]},
    ]
    by_addr = {w["address"]: w for w in wallets}
    ev = asyncio.Event()
    ev.set()

    async def go():
        await server._scan_wallets("j", wallets, "KEY", by_addr, [], [], ["funded1", "empty1"], ev)
    run(go())
    wops = {op._filter["id"]: op._doc["$set"] for op in fdb.wallets.ops if hasattr(op, "_filter")}
    assert wops["w1"]["balance_usd"] == 75000.0 and wops["w1"]["balance_error"] is None and wops["w1"]["balance_checked_at"]
    assert wops["w2"]["balance_usd"] == 0 and wops["w2"]["balance_error"] is None
    cache_ids = [op._filter["wallet_id"] for op in fdb.asset_cache.ops if hasattr(op, "_filter")]
    assert cache_ids == ["w1"]
