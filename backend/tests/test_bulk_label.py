# Bulk import: optional per-item label (iteration_3)
import os
import secrets
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")


def _addr():
    return "0x" + secrets.token_hex(20)


@pytest.fixture(scope="module")
def ctx():
    s = requests.Session()
    created = []
    yield s, created
    for wid in created:
        s.delete(f"{BASE_URL}/api/wallets/{wid}")


def _find(s, addr):
    r = s.get(f"{BASE_URL}/api/wallets", params={"limit": 500})
    for w in r.json()["items"]:
        if w["address"].lower() == addr.lower():
            return w
    return None


def test_label_used_and_fallback(ctx):
    s, created = ctx
    a1, a2, a3 = _addr(), _addr(), _addr()
    r = s.post(f"{BASE_URL}/api/wallets/bulk-import", json={"addresses": [
        {"address": a1, "derivation_index": 0, "label": "TEST_Frase 1"},
        {"address": a2, "derivation_index": 5},
        {"address": a3, "derivation_index": 2, "label": "   "},
    ]})
    assert r.status_code == 202, r.text
    assert r.json()["queued"] == 3
    w1, w2, w3 = _find(s, a1), _find(s, a2), _find(s, a3)
    for w in (w1, w2, w3):
        assert w is not None
        created.append(w["id"])
        assert w["source"] == "seed_import"
        assert "_id" not in w
    assert w1["label"] == "TEST_Frase 1"
    assert w2["label"] == "Conta 5"
    assert w3["label"] == "Conta 2"


def test_label_too_long_rejected(ctx):
    s, _ = ctx
    r = s.post(f"{BASE_URL}/api/wallets/bulk-import", json={"addresses": [
        {"address": _addr(), "derivation_index": 0, "label": "x" * 61}]})
    assert r.status_code == 422


def test_duplicate_reimport_counts(ctx):
    s, created = ctx
    a = _addr()
    r = s.post(f"{BASE_URL}/api/wallets/bulk-import", json={"addresses": [
        {"address": a, "derivation_index": 0, "label": "TEST_Frase 1"},
        {"address": a.upper().replace("0X", "0x"), "derivation_index": 0, "label": "TEST_Frase 2"},
        {"address": "not-an-address", "derivation_index": 0, "label": "TEST_Frase 3"},
    ]})
    assert r.status_code == 202, r.text
    d = r.json()
    assert d["queued"] == 1 and d["duplicates"] == 1 and d["invalid"] == 1
    w = _find(s, a)
    created.append(w["id"])
    assert w["label"] == "TEST_Frase 1"
    r2 = s.post(f"{BASE_URL}/api/wallets/bulk-import", json={"addresses": [
        {"address": a, "derivation_index": 0, "label": "TEST_again"}]})
    assert r2.status_code == 202
    assert r2.json()["queued"] == 0 and r2.json()["duplicates"] == 1
