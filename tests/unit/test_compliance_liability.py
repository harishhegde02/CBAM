"""Certificate liability per shipment against the benchmark (SEE 2.28507552)."""

import datetime

import pytest

from app.modules.compliance.budget import save_settings
from app.modules.compliance.liability import NO_SEE_WARNING, liability_summary, price_for, quarter_of
from app.modules.gaps.register import get_or_create_workspace
from tests.compliance_helpers import BENCH_SEE, calculated_workspace, customer, ship
from tests.helpers import benchmark_inputs, set_inputs

D = datetime.date
REL = 1e-9


def test_quarter_and_price_lookup():
    assert quarter_of(D(2026, 1, 1)) == "Q1 2026"
    assert quarter_of(D(2026, 9, 30)) == "Q3 2026"
    assert price_for(D(2026, 2, 1)) == (75.36, "Q1 2026", True)
    assert price_for(D(2026, 5, 1)) == (75.28, "Q2 2026", True)
    assert price_for(D(2026, 8, 1)) == (82.32, "Q3 2026", True)
    assert price_for(D(2026, 11, 1)) == (82.32, "Q3 2026", False)


def test_benchmark_shipment_cost(db, workspace):
    calculated_workspace(db, workspace)
    c = customer(db, workspace.id)
    ship(db, workspace.id, c.id, 25.0, D(2026, 8, 15), "Q3-1")
    summary = liability_summary(db, workspace.id, 2026)
    line = summary.shipments[0]
    assert summary.label == "ESTIMATE"
    assert line.see_tco2_per_t == pytest.approx(BENCH_SEE, rel=REL)
    assert line.certificates == pytest.approx(BENCH_SEE * 25, rel=REL)
    assert line.cost_eur == pytest.approx(BENCH_SEE * 25 * 82.32, rel=REL)
    assert round(line.cost_eur) == 4703
    assert line.cost_p5_eur < line.cost_eur < line.cost_p95_eur
    assert line.price_published and line.passport_status == "Draft"
    assert any("Draft" in w for w in line.warnings)


def test_quarter_price_and_unpublished_flag(db, workspace):
    calculated_workspace(db, workspace)
    c = customer(db, workspace.id)
    ship(db, workspace.id, c.id, 10.0, D(2026, 2, 1), "Q1")
    ship(db, workspace.id, c.id, 10.0, D(2026, 11, 20), "Q4")
    lines = {x.invoice_ref: x for x in liability_summary(db, workspace.id, 2026).shipments}
    assert lines["Q1"].cost_eur == pytest.approx(BENCH_SEE * 10 * 75.36, rel=REL)
    assert lines["Q4"].price_eur == 82.32 and not lines["Q4"].price_published
    assert any("not yet published" in w for w in lines["Q4"].warnings)


def test_benchmark_cscf_and_carbon_price_paid(db, workspace):
    calculated_workspace(db, workspace)
    save_settings(db, workspace.id, 2026, benchmark_tco2_per_t=1.0, cscf=1.0, carbon_price_paid_eur_per_t=10.0)
    c = customer(db, workspace.id)
    ship(db, workspace.id, c.id, 25.0, D(2026, 8, 15), "B1")
    line = liability_summary(db, workspace.id, 2026).shipments[0]
    per_t = BENCH_SEE - 1.0 * 0.975 * 1.0
    assert line.certificates == pytest.approx(per_t * 25, rel=REL)
    assert line.cost_eur == pytest.approx((per_t * 82.32 - 10.0) * 25, rel=REL)


def test_liability_stays_on_pinned_version(db, workspace):
    calculated_workspace(db, workspace)
    c = customer(db, workspace.id)
    ship(db, workspace.id, c.id, 25.0, D(2026, 8, 15), "P1")
    set_inputs(db, workspace, benchmark_inputs(electricity__consumed__value=500000.0))
    from app.modules.calculation.workspace_calc import run_workspace_calculation

    run_workspace_calculation(db, workspace.id)
    db.commit()
    line = liability_summary(db, workspace.id, 2026).shipments[0]
    assert line.passport_version == 1
    assert line.see_tco2_per_t == pytest.approx(BENCH_SEE, rel=REL)


def test_incomplete_passport_counts_tonnes_but_no_liability(db):
    ws = get_or_create_workspace(db, "WS-EMPTY")
    db.commit()
    c = customer(db, ws.id)
    ship(db, ws.id, c.id, 20.0, D(2026, 5, 1), "E1")
    summary = liability_summary(db, ws.id, 2026)
    line = summary.shipments[0]
    assert not line.liability_known and line.cost_eur is None
    assert NO_SEE_WARNING in line.warnings
    assert summary.year_total.tonnes == 20.0 and summary.year_total.shipments_without_liability == 1
    from app.modules.compliance.thresholds import workspace_thresholds

    assert workspace_thresholds(db, ws.id, 2026)[0].shipped_t == 20.0


def test_aggregates_per_quarter_customer_year(db, workspace):
    calculated_workspace(db, workspace)
    a = customer(db, workspace.id, "A")
    b = customer(db, workspace.id, "B")
    ship(db, workspace.id, a.id, 10.0, D(2026, 2, 1), "A1")
    ship(db, workspace.id, a.id, 5.0, D(2026, 8, 1), "A2")
    ship(db, workspace.id, b.id, 20.0, D(2026, 8, 2), "B1")
    s = liability_summary(db, workspace.id, 2026)
    q = {t.key: t for t in s.by_quarter}
    assert q["Q1 2026"].tonnes == 10.0 and q["Q3 2026"].tonnes == 25.0 and q["Q2 2026"].tonnes == 0.0
    assert q["Q3 2026"].cost_eur == pytest.approx(BENCH_SEE * 25 * 82.32, rel=REL)
    cust = {t.key: t for t in s.by_customer}
    assert cust["A"].tonnes == 15.0 and cust["B"].tonnes == 20.0
    assert s.year_total.cost_eur == pytest.approx(sum(t.cost_eur for t in s.by_quarter), rel=REL)
    assert s.year_total.cost_p5_eur < s.year_total.cost_eur < s.year_total.cost_p95_eur


def test_pre_2026_shipment_owes_nothing(db, workspace):
    calculated_workspace(db, workspace)
    c = customer(db, workspace.id)
    ship(db, workspace.id, c.id, 10.0, D(2025, 6, 1), "OLD")
    line = liability_summary(db, workspace.id, 2025).shipments[0]
    assert line.certificates == 0.0 and "transitional" in line.warnings[0]
