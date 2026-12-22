# Multi-wallet crypto dashboard (Alchemy) - API regression tests
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
API = f"{BASE_URL}/api"
VITALIK = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"
SOL_SEEDED = "vines1vzrYbzLMRdu58ou5XTby4qAqVRLmqo36NKPTg"
TEST_EVM = "0x000000000000000000000000000000000000dEaD"
T = 120


@pytest.fixture(scope="module")
def s():
    return requests.Session()


@pytest.fixture(scope="module")
def created(s):
    ids = []
    yield ids
    for i in ids:
        s.delete(f"{API}/wallets/{i}", timeout=T)


@pytest.fixture(scope="module")
def seeded(s):
    ws = s.get(f"{API}/wallets", params={"limit":500}, timeout=T).json()["items"]
    evm = next((w for w in ws if w["address"].lower() == VITALIK.lower()), None)
    sol = next((w for w in ws if w["address"] == SOL_SEEDED), None)
    if not evm or not sol:
        pytest.skip("seeded wallets missing")
    return evm, sol


# Networks
def test_networks(s):
    r = s.get(f"{API}/networks", timeout=T)
    assert r.status_code == 200
    d = r.json()
    assert len(d) == 23
    assert sum(1 for n in d if n["type"] == "evm") == 20
    assert any(n["id"] == "solana-mainnet" and n["type"] == "solana" for n in d)


# Wallet create validation
@pytest.mark.parametrize("addr,nets", [
    ("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa", ["solana-mainnet"]),
    ("bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq", ["solana-mainnet"]),
    ("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa", ["eth-mainnet"]),
    (TEST_EVM, ["solana-mainnet"]),
    (SOL_SEEDED[:-1] + "X", ["eth-mainnet"]),
    (TEST_EVM, ["fake-net"]),
    (TEST_EVM, []),
])
def test_create_rejected(s, addr, nets):
    r = s.post(f"{API}/wallets", json={"label": "TEST_bad", "address": addr, "networks": nets}, timeout=T)
    assert r.status_code == 422, r.text


def test_create_empty_label(s):
    r = s.post(f"{API}/wallets", json={"label": "", "address": TEST_EVM, "networks": ["eth-mainnet"]}, timeout=T)
    assert r.status_code == 422


def test_create_whitespace_label(s, created):
    r = s.post(f"{API}/wallets", json={"label": "   ", "address": TEST_EVM, "networks": ["eth-mainnet"]}, timeout=T)
    if r.status_code == 201:
        created.append(r.json()["id"])
        s.delete(f"{API}/wallets/{r.json()['id']}", timeout=T)
        created.remove(r.json()["id"])
    assert r.status_code == 422, f"whitespace label accepted: {r.text}"


def test_duplicate_case_insensitive(s, seeded):
    r = s.post(f"{API}/wallets", json={"label": "TEST_dup", "address": VITALIK.lower(), "networks": ["eth-mainnet"]}, timeout=T)
    assert r.status_code == 409
    r = s.post(f"{API}/wallets", json={"label": "TEST_dup", "address": SOL_SEEDED, "networks": ["solana-mainnet"]}, timeout=T)
    assert r.status_code == 409


# CRUD flow
def test_crud_flow(s, created):
    r = s.post(f"{API}/wallets", json={"label": "TEST_dead", "address": TEST_EVM, "networks": ["eth-mainnet", "eth-mainnet", "base-mainnet"]}, timeout=T)
    assert r.status_code == 201, r.text
    w = r.json()
    created.append(w["id"])
    assert w["chain_type"] == "evm" and w["networks"] == ["eth-mainnet", "base-mainnet"]
    assert "_id" not in w
    lst = s.get(f"{API}/wallets", params={"limit":500}, timeout=T).json()["items"]
    assert any(x["id"] == w["id"] for x in lst)
    # patch
    r = s.patch(f"{API}/wallets/{w['id']}", json={"label": "TEST_renamed", "networks": ["arb-mainnet"]}, timeout=T)
    assert r.status_code == 200
    assert r.json()["label"] == "TEST_renamed" and r.json()["networks"] == ["arb-mainnet"]
    r = s.patch(f"{API}/wallets/{w['id']}", json={"networks": ["solana-mainnet"]}, timeout=T)
    assert r.status_code == 422
    r = s.patch(f"{API}/wallets/{w['id']}", json={"networks": []}, timeout=T)
    assert r.status_code == 422
    # delete
    r = s.delete(f"{API}/wallets/{w['id']}", timeout=T)
    assert r.status_code == 204
    created.remove(w["id"])
    assert s.delete(f"{API}/wallets/{w['id']}", timeout=T).status_code == 404
    assert s.get(f"{API}/wallets/{w['id']}/assets", timeout=T).status_code == 404
    assert s.patch(f"{API}/wallets/{w['id']}", json={"label": "x"}, timeout=T).status_code == 404


# Assets + cache
def test_assets_cache_evm(s, seeded):
    evm, _ = seeded
    r1 = s.get(f"{API}/wallets/{evm['id']}/assets", params={"refresh": "true"}, timeout=T)
    assert r1.status_code == 200, r1.text
    d = r1.json()
    assert d["cached"] is False
    for k in ["tokens", "total_usd", "unpriced_count", "partial_errors", "fetched_at"]:
        assert k in d
    assert len(d["tokens"]) > 0
    t = d["tokens"][0]
    for k in ["network", "symbol", "amount", "price_usd", "value_usd"]:
        assert k in t
    assert isinstance(t["amount"], str)
    assert any(x["native"] and x["network"] == "eth-mainnet" for x in d["tokens"])
    assert abs(d["total_usd"] - round(sum(x["value_usd"] or 0 for x in d["tokens"]), 2)) < 0.02
    assert d["unpriced_count"] == sum(1 for x in d["tokens"] if x["value_usd"] is None)
    r2 = s.get(f"{API}/wallets/{evm['id']}/assets", timeout=T).json()
    assert r2["cached"] is True and r2["fetched_at"] == d["fetched_at"]


def test_assets_solana(s, seeded):
    _, sol = seeded
    r = s.get(f"{API}/wallets/{sol['id']}/assets", timeout=T)
    assert r.status_code == 200, r.text
    d = r.json()
    assert all(t["network"] == "solana-mainnet" for t in d["tokens"])


# Transfers
def test_transfers_evm_pagination(s, seeded):
    evm, _ = seeded
    r = s.get(f"{API}/wallets/{evm['id']}/transfers", params={"networks": "eth-mainnet,base-mainnet", "limit": 10}, timeout=T)
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["transfers"]) > 0
    assert all(t["direction"] in ("in", "out", "self", "other") for t in d["transfers"])
    assert all(t["network"] in ("eth-mainnet", "base-mainnet") for t in d["transfers"])
    assert d["next_page"]
    r2 = s.get(f"{API}/wallets/{evm['id']}/transfers", params={"networks": "eth-mainnet,base-mainnet", "limit": 10, "page_key": d["next_page"]}, timeout=T)
    assert r2.status_code == 200
    h1 = {t["hash"] + str(t.get("contract")) + str(t.get("value")) for t in d["transfers"]}
    h2 = {t["hash"] + str(t.get("contract")) + str(t.get("value")) for t in r2.json()["transfers"]}
    assert len(r2.json()["transfers"]) > 0 and h1 != h2


def test_transfers_too_many_networks(s, seeded):
    evm, _ = seeded
    r = s.get(f"{API}/wallets/{evm['id']}/transfers", params={"networks": ",".join(evm["networks"][:6])}, timeout=T)
    assert r.status_code == 422
    r = s.get(f"{API}/wallets/{evm['id']}/transfers", timeout=T)  # default: all 7 networks
    assert r.status_code == 422


def test_transfers_solana(s, seeded):
    _, sol = seeded
    r = s.get(f"{API}/wallets/{sol['id']}/transfers", params={"limit": 5}, timeout=T)
    assert r.status_code == 200, r.text
    d = r.json()
    assert len(d["transfers"]) > 0
    assert all(t["status"] in ("success", "failed") for t in d["transfers"])
    if d["next_page"]:
        r2 = s.get(f"{API}/wallets/{sol['id']}/transfers", params={"limit": 5, "page_key": d["next_page"]}, timeout=T)
        assert r2.status_code == 200
        assert {t["hash"] for t in d["transfers"]}.isdisjoint({t["hash"] for t in r2.json()["transfers"]})


# Portfolio aggregation
def test_portfolio(s, seeded):
    r = s.get(f"{API}/portfolio", timeout=T)
    assert r.status_code == 200, r.text
    d = r.json()
    for k in ["total_usd", "by_network", "top_holdings", "wallets", "unpriced_count"]:
        assert k in d
    rows = [w for w in d["wallets"] if not w.get("error")]
    assert abs(d["total_usd"] - sum(w["total_usd"] for w in rows)) < 0.05
    assert abs(d["total_usd"] - sum(n["value_usd"] for n in d["by_network"])) < 1
    assert len(d["top_holdings"]) <= 15
    vals = [h["value_usd"] for h in d["top_holdings"]]
    assert vals == sorted(vals, reverse=True)
