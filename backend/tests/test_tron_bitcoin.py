# TRON + Bitcoin wallet support: bulk-import, balances, assets, transfers(unsupported), validation.
# NEVER calls DELETE /api/wallets (real user data). Cleanup by id only.
import os
import time
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
USER = os.environ.get("TEST_APP_USER", "donas")
PWD = os.environ.get("TEST_APP_PWD", "Ads102030@@")

TRON = "TN3W4H6rK2ce4vX9YnFQHwKENnHjoxb3m9"
BTC_SEGWIT = "bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlh"
BTC_LEGACY = "1LqBGSKuX5yYUonjxT5qGfpUsXKYYWeabA"
TEST_ADDRS = [TRON, BTC_SEGWIT, BTC_LEGACY]


@pytest.fixture(scope="module")
def s():
    sess = requests.Session()
    r = sess.post(f"{BASE_URL}/api/auth/login", json={"username": USER, "password": PWD}, timeout=30)
    if r.status_code != 200:
        pytest.skip(f"login failed {r.status_code}")
    sess.headers["Authorization"] = f"Bearer {r.json()['token']}"
    yield sess
    # cleanup by id of our addresses only
    for w in _find_ours(sess):
        sess.delete(f"{BASE_URL}/api/wallets/{w['id']}", timeout=30)


def _find_ours(sess):
    out, skip = [], 0
    while True:
        r = sess.get(f"{BASE_URL}/api/wallets", params={"skip": skip, "limit": 500, "sort": "created"}, timeout=60)
        d = r.json()
        out += [w for w in d["items"] if w["address"] in TEST_ADDRS]
        skip += 500
        if skip >= d["total"]:
            break
    return out


@pytest.fixture(scope="module")
def imported(s):
    payload = {"addresses": [
        {"address": TRON, "derivation_index": 0, "label": "TEST_TRON", "chain_type": "tron"},
        {"address": BTC_SEGWIT, "derivation_index": 0, "label": "TEST_BTC_SEGWIT", "chain_type": "bitcoin"},
        {"address": BTC_LEGACY, "derivation_index": 0, "label": "TEST_BTC_LEGACY", "chain_type": "bitcoin"},
    ]}
    r = s.post(f"{BASE_URL}/api/wallets/bulk-import", json=payload, timeout=30)
    assert r.status_code == 202, r.text
    d = r.json()
    job = None
    for _ in range(40):
        job = s.get(f"{BASE_URL}/api/import-jobs/{d['job_id']}", timeout=30).json()
        if job["status"] != "running":
            break
        time.sleep(2)
    ours = {w["address"]: w for w in _find_ours(s)}
    return {"resp": d, "job": job, "wallets": ours}


class TestTronBitcoin:
    def test_bulk_import_queued(self, imported):
        assert imported["resp"]["queued"] == 3, imported["resp"]
        assert imported["resp"]["invalid"] == 0
        assert imported["job"]["status"] == "done", imported["job"]

    def test_chain_types_and_networks(self, imported):
        w = imported["wallets"]
        assert w[TRON]["chain_type"] == "tron" and w[TRON]["networks"] == ["tron-mainnet"]
        for a in (BTC_SEGWIT, BTC_LEGACY):
            assert w[a]["chain_type"] == "bitcoin" and w[a]["networks"] == ["bitcoin-mainnet"]

    def test_balances_positive(self, imported):
        w = imported["wallets"]
        # legacy 1LqBGS... is fully spent on-chain (funded==spent), so only TRON + segwit must be > 0
        for a in TEST_ADDRS:
            print(a, w[a]["balance_usd"], w[a].get("balance_error"))
            assert not w[a].get("balance_error")
        assert w[TRON]["balance_usd"] > 0 and w[BTC_SEGWIT]["balance_usd"] > 0

    def test_assets_tron(self, s, imported):
        r = s.get(f"{BASE_URL}/api/wallets/{imported['wallets'][TRON]['id']}/assets", params={"refresh": "true"}, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        print("TRON tokens", [(t["symbol"], t["amount"], t["value_usd"]) for t in d["tokens"]], d["total_usd"])
        syms = [t["symbol"] for t in d["tokens"]]
        assert "TRX" in syms and d["total_usd"] > 0

    @pytest.mark.parametrize("addr", [BTC_SEGWIT, BTC_LEGACY])
    def test_assets_btc(self, s, imported, addr):
        r = s.get(f"{BASE_URL}/api/wallets/{imported['wallets'][addr]['id']}/assets", params={"refresh": "true"}, timeout=60)
        assert r.status_code == 200, r.text
        d = r.json()
        print(addr, [(t["symbol"], t["amount"], t["price_usd"], t["value_usd"]) for t in d["tokens"]])
        if addr == BTC_LEGACY:
            assert d["tokens"] == [] and d["total_usd"] == 0  # real on-chain balance is 0
        else:
            assert d["tokens"][0]["symbol"] == "BTC" and d["tokens"][0]["price_usd"] > 0

    @pytest.mark.parametrize("addr", TEST_ADDRS)
    def test_transfers_unsupported(self, s, imported, addr):
        r = s.get(f"{BASE_URL}/api/wallets/{imported['wallets'][addr]['id']}/transfers", timeout=30)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["transfers"] == [] and d["unsupported"] is True

    def test_reimport_duplicates(self, s, imported):
        r = s.post(f"{BASE_URL}/api/wallets/bulk-import", json={"addresses": [
            {"address": TRON, "derivation_index": 0, "chain_type": "tron"},
            {"address": BTC_LEGACY, "derivation_index": 0, "chain_type": "bitcoin"}]}, timeout=30)
        assert r.status_code == 202 and r.json()["duplicates"] == 2 and r.json()["queued"] == 0

    def test_chain_type_mismatch_invalid(self, s, imported):
        r = s.post(f"{BASE_URL}/api/wallets/bulk-import", json={"addresses": [
            {"address": TRON, "derivation_index": 0, "chain_type": "bitcoin"}]}, timeout=30)
        assert r.status_code == 422

    @pytest.mark.parametrize("bad", [
        "TN3W4H6rK2ce4vX9YnFQHwKENnHjoxb3m8",  # bad tron checksum
        "TN3W4H6rK2ce4vX9YnFQHwKENnHjoxb3",  # short tron
        "1LqBGSKuX5yYUonjxT5qGfpUsXKYYWeabB",  # bad btc checksum
        "bc1qxy2kgdygjrsqtzq2n0yrf2493p83kkfjhx0wlx",  # bad bech32 checksum
        "bc1qzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz",  # garbage bech32
    ])
    def test_manual_create_malformed(self, s, bad):
        r = s.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_bad", "address": bad, "networks": ["tron-mainnet" if bad.startswith("T") else "bitcoin-mainnet"]}, timeout=30)
        print(bad, r.status_code, r.text[:200])
        if r.status_code == 201:
            s.delete(f"{BASE_URL}/api/wallets/{r.json()['id']}")
        assert r.status_code == 422, r.text
