"""Priority 3 end-to-end through the HTTP API: buyer -> shipments -> check -> summary -> dismiss anomaly."""

import datetime

import pytest

from tests.compliance_helpers import BENCH_SEE, calculated_workspace, month_bill

V1 = "/api/v1/compliance"
TODAY = "2026-11-29"


@pytest.fixture()
def ready(db, workspace):
    values = [20000, 20500, 19800, 20200, 46000, 20100, 19900, 20300]
    for m, v in zip(range(1, 9), values):
        month_bill(db, workspace.id, 2026, m, "electricity", v)
        month_bill(db, workspace.id, 2026, m, "fuel", 1250.0)
    calculated_workspace(db, workspace)
    return workspace


def test_full_compliance_flow(api, ready):
    ws = ready.id
    r = api.post(f"{V1}/customers", json={"workspace_id": ws, "name": "Buyer GmbH", "country": "DE"})
    assert r.status_code == 201, r.text
    buyer = r.json()

    r = api.put(f"{V1}/customers/{buyer['id']}/other-imports", json={"year": 2026, "other_known_cbam_imports_t": 10})
    assert r.json()["other_known_imports"] == {"2026": 10.0}

    for ref, day, tonnes in (("INV-1", "2026-03-10", 20.0), ("INV-2", "2026-08-15", 16.0)):
        r = api.post(f"{V1}/shipments", json={"workspace_id": ws, "customer_id": buyer["id"], "ship_date": day,
                                              "tonnes": tonnes, "invoice_ref": ref, "status": "shipped"})
        assert r.status_code == 201, r.text

    # validation: duplicate invoice ref and negative tonnes
    dup = {"workspace_id": ws, "customer_id": buyer["id"], "ship_date": "2026-09-01", "tonnes": 1.0,
           "invoice_ref": "INV-1"}
    assert api.post(f"{V1}/shipments", json=dup).status_code == 409
    assert api.post(f"{V1}/shipments", json={**dup, "invoice_ref": "NEG", "tonnes": -2}).status_code == 400

    # 46 t known; a 6 t shipment would cross 50 t
    r = api.post(f"{V1}/shipments/check", json={"workspace_id": ws, "customer_id": buyer["id"],
                                                "ship_date": "2026-12-01", "tonnes": 6.0})
    check = r.json()
    assert check["crosses_threshold"] and check["after_t"] == pytest.approx(52.0)
    assert check["message"].startswith("This shipment takes Buyer GmbH to 52.00 t in 2026")

    api.put(f"{V1}/settings", json={"workspace_id": ws, "year": 2026, "target_see": 2.2,
                                    "annual_budget_tco2": 500.0})

    r = api.get(f"{V1}/summary", params={"workspace_id": ws, "year": 2026, "today": TODAY})
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["label"] == "ESTIMATE"
    t = s["thresholds"][0]
    assert t["shipped_t"] == 36.0 and t["buyer_total_known_t"] == 46.0 and t["level"] == "warning"
    q3 = next(q for q in s["liability"]["by_quarter"] if q["key"] == "Q3 2026")
    assert q3["cost_eur"] == pytest.approx(BENCH_SEE * 16 * 82.32, rel=1e-9)
    assert s["budget"]["months"][0]["see_basis"].startswith("estimated")
    assert s["forecast"]["tco2"]["method"] == "linear" and s["forecast"]["tco2"]["months_used"] == 8
    codes = {a["code"] for a in s["alerts"]}
    assert {"threshold_level", "see_above_target", "budget_exceeded", "bill_anomalies"} <= codes
    assert any(d["kind"] == "declaration" for d in s["deadlines"])

    r = api.post(f"{V1}/penalty-estimate", json={"workspace_id": ws, "year": 2026, "pct_not_surrendered": 10})
    pen = r.json()
    assert pen["label"] == "ESTIMATE"
    assert pen["certificates_due"] == pytest.approx(BENCH_SEE * 36, rel=1e-9)
    assert pen["certificates_still_owed"] == pytest.approx(BENCH_SEE * 36 * 0.10, rel=1e-9)
    unauth = api.post(f"{V1}/penalty-estimate", json={"workspace_id": ws, "year": 2026, "pct_not_surrendered": 10,
                                                       "authorised": False}).json()
    assert unauth["exempt_from_surrender"] is True
    assert unauth["certificates_still_owed"] is None and unauth["still_owed_cost_eur"] is None
    assert unauth["penalty_min_eur"] == pytest.approx(300.0 * BENCH_SEE * 36, rel=1e-9)

    anomalies = api.get(f"{V1}/anomalies", params={"workspace_id": ws}).json()
    flag = next(a for a in anomalies["anomalies"] if a["stream"] == "electricity")
    assert flag["period_start"] == "2026-05-01"
    assert api.post(f"{V1}/anomalies/{flag['id']}/dismiss", json={"reason": "x", "actor": "A"}).status_code == 422
    r = api.post(f"{V1}/anomalies/{flag['id']}/dismiss", json={"reason": "Extra shift in May", "actor": "Asha"})
    assert r.status_code == 200 and r.json()["status"] == "dismissed"

    notes = api.get(f"{V1}/notifications", params={"workspace_id": ws, "year": 2026, "today": TODAY}).json()
    assert notes and api.get(f"{V1}/notifications", params={"workspace_id": ws, "year": 2026,
                                                             "today": TODAY}).json() == notes
    r = api.post(f"{V1}/notifications/{notes[0]['id']}/read")
    assert r.status_code == 200 and r.json()["read_at"] is not None

    deadlines = api.get(f"{V1}/deadlines", params={"workspace_id": ws, "year": 2026, "today": TODAY}).json()
    assert {"declaration", "certificate_sales", "price_publication"} <= {d["kind"] for d in deadlines}


def test_unknown_ids_are_404(api, ready):
    assert api.patch(f"{V1}/customers/999", json={"name": "x"}).status_code == 404
    assert api.post(f"{V1}/anomalies/999/dismiss", json={"reason": "abc", "actor": "A"}).status_code == 404
    assert api.post(f"{V1}/notifications/999/read").status_code == 404
    assert api.post(f"{V1}/customers", json={"workspace_id": "NOPE", "name": "x"}).status_code == 404
