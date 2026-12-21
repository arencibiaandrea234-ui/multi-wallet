# Tests for GET /api/wallets/export.csv (CSV export feature) + route-capture regression
import csv
import io
import os
import uuid
import pytest
import requests

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL").rstrip("/")
HEADER = ["nome", "endereco", "tipo", "origem", "indice_derivacao", "saldo_usd", "verificado_em"]
VITALIK = "0xd8dA6BF26964aF9D7eEd9e03E53415D37aA96045"
PHRASE_WORDS = ["abandon", "junk", "test test test"]


def rand_addr():
    return "0x" + uuid.uuid4().hex + uuid.uuid4().hex[:8]


def parse(resp):
    text = resp.content.decode("utf-8")
    assert text.startswith("\ufeff"), "BOM missing"
    rows = list(csv.reader(io.StringIO(text[1:])))
    return text, rows


@pytest.fixture(scope="module")
def created():
    ids = []
    s = requests.Session()
    formula = s.post(f"{BASE_URL}/api/wallets", json={"label": "=1+1", "address": rand_addr(), "networks": ["eth-mainnet"]})
    assert formula.status_code == 201, formula.text
    ids.append(formula.json()["id"])
    others = {}
    for lbl in ["+SUM(A1)", "-2", "@cmd", "TEST_normal"]:
        r = s.post(f"{BASE_URL}/api/wallets", json={"label": lbl, "address": rand_addr(), "networks": ["eth-mainnet"]})
        assert r.status_code == 201, r.text
        ids.append(r.json()["id"])
        others[lbl] = r.json()
    vit = s.post(f"{BASE_URL}/api/wallets", json={"label": "TEST_Vit", "address": VITALIK, "networks": ["eth-mainnet"]})
    assert vit.status_code == 201, vit.text
    ids.append(vit.json()["id"])
    a = s.get(f"{BASE_URL}/api/wallets/{vit.json()['id']}/assets?refresh=true", timeout=90)
    data = {"formula": formula.json(), "others": others, "vit": vit.json(), "vit_assets_status": a.status_code,
            "vit_total": a.json().get("total_usd") if a.status_code == 200 else None, "ids": ids}
    yield data
    for i in ids:
        s.delete(f"{BASE_URL}/api/wallets/{i}")


class TestExportCsv:
    def test_headers_and_format(self, created):
        r = requests.get(f"{BASE_URL}/api/wallets/export.csv?balance=all")
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        cd = r.headers.get("content-disposition", "")
        assert cd.startswith("attachment") and ".csv" in cd
        _, rows = parse(r)
        assert rows[0] == HEADER
        assert len(rows) - 1 >= 6

    def test_formula_escape(self, created):
        _, rows = parse(requests.get(f"{BASE_URL}/api/wallets/export.csv?balance=all"))
        labels = {row[1].lower(): row[0] for row in rows[1:]}
        assert labels[created["formula"]["address"].lower()] == "'=1+1"
        for lbl, w in created["others"].items():
            exp = "'" + lbl if lbl[0] in "=+-@" else lbl
            assert labels[w["address"].lower()] == exp

    def test_row_fields_manual(self, created):
        _, rows = parse(requests.get(f"{BASE_URL}/api/wallets/export.csv?balance=all"))
        row = next(r for r in rows[1:] if r[1].lower() == created["formula"]["address"].lower())
        assert row[2] == "evm" and row[3] == "manual" and row[4] == "" and row[5] == "0.00" and row[6] == ""

    def test_sorted_desc(self, created):
        _, rows = parse(requests.get(f"{BASE_URL}/api/wallets/export.csv?balance=all"))
        bal = [float(r[5]) for r in rows[1:]]
        assert bal == sorted(bal, reverse=True)

    def test_funded_default(self, created):
        r = requests.get(f"{BASE_URL}/api/wallets/export.csv")
        assert r.status_code == 200
        _, rows = parse(r)
        assert rows[0] == HEADER
        assert all(float(x[5]) > 0 for x in rows[1:])
        addrs = [x[1].lower() for x in rows[1:]]
        assert created["formula"]["address"].lower() not in addrs
        if created["vit_assets_status"] == 200 and (created["vit_total"] or 0) > 0:
            assert VITALIK.lower() in addrs
            assert rows[1][1].lower() == VITALIK.lower()
            assert rows[1][6] != ""
        else:
            pytest.skip(f"Vitalik balance unavailable: {created['vit_assets_status']}")

    def test_funded_explicit_equals_default(self, created):
        a = parse(requests.get(f"{BASE_URL}/api/wallets/export.csv?balance=funded"))[1]
        b = parse(requests.get(f"{BASE_URL}/api/wallets/export.csv"))[1]
        assert a == b

    def test_no_phrase_and_no_internal_fields(self, created):
        text, rows = parse(requests.get(f"{BASE_URL}/api/wallets/export.csv?balance=all"))
        for w in PHRASE_WORDS:
            assert w not in text
        assert all(len(r) == 7 for r in rows)


class TestRouteRegression:
    def test_get_wallet_by_id(self, created):
        r = requests.get(f"{BASE_URL}/api/wallets/{created['formula']['id']}")
        assert r.status_code == 200
        assert r.json()["label"] == "=1+1"
        assert "_id" not in r.json() and "address_key" not in r.json()

    def test_unknown_id_404(self):
        assert requests.get(f"{BASE_URL}/api/wallets/nonexistent-xyz").status_code == 404

    def test_list_and_portfolio(self, created):
        r = requests.get(f"{BASE_URL}/api/wallets?balance=all&limit=50")
        assert r.status_code == 200 and r.json()["total"] >= 6
        p = requests.get(f"{BASE_URL}/api/portfolio")
        assert p.status_code == 200 and p.json()["total_wallets"] >= 6

    def test_patch_wallet(self, created):
        wid = created["others"]["TEST_normal"]["id"]
        r = requests.patch(f"{BASE_URL}/api/wallets/{wid}", json={"label": "TEST_renamed"})
        assert r.status_code == 200 and r.json()["label"] == "TEST_renamed"
        assert requests.get(f"{BASE_URL}/api/wallets/{wid}").json()["label"] == "TEST_renamed"

    def test_export_csv_not_deletable_as_id(self):
        # DELETE /wallets/export.csv should be a 404 (treated as id), not wipe anything
        r = requests.delete(f"{BASE_URL}/api/wallets/export.csv")
        assert r.status_code in (404, 405)
