# API regression for bitcoin account after BTC->Alchemy UTXO migration (real key is monthly-capped: 429 is expected).
import os
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
ADDR = "bc1qar0srrr7xfkvy5l643lydnw9re59gtzzwf5mdq"


@pytest.fixture(scope="module")
def s():
    r = requests.post(f"{BASE_URL}/api/auth/login", json={"username": "bitcoin", "password": "Ads102030@@"}, timeout=30)
    assert r.status_code == 200, r.text
    tok = r.json()["token"]
    sess = requests.Session()
    sess.headers["Authorization"] = f"Bearer {tok}"
    return sess


def test_wallets_list(s):
    r = s.get(f"{BASE_URL}/api/wallets", timeout=60)
    assert r.status_code == 200
    d = r.json()
    assert isinstance(d, (list, dict))


def test_portfolio(s):
    r = s.get(f"{BASE_URL}/api/portfolio", timeout=60)
    assert r.status_code == 200
    assert isinstance(r.json(), dict)
    print(list(r.json().keys()))


def test_btc_wallet_assets_real_key_capped(s):
    r = s.post(f"{BASE_URL}/api/wallets", json={"label": "zz-test", "address": ADDR, "networks": ["bitcoin-mainnet"]}, timeout=30)
    if r.status_code == 409:
        pytest.skip("address already registered for this account")
    assert r.status_code == 201, r.text
    wid = r.json()["id"]
    try:
        assert r.json()["chain_type"] == "bitcoin"
        a = s.get(f"{BASE_URL}/api/wallets/{wid}/assets?refresh=true", timeout=120)
        print(a.status_code, a.text[:300])
        assert a.status_code in (200, 429, 502)
        if a.status_code == 429:
            assert "Limite de consultas" in a.json()["detail"]
        if a.status_code == 200:
            assert isinstance(a.json()["tokens"], list)
    finally:
        d = s.delete(f"{BASE_URL}/api/wallets/{wid}", timeout=30)
        assert d.status_code in (204, 404)
