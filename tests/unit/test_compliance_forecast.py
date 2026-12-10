"""Year-end forecast: run-rate, linear trend, band, pro-rated months."""

import datetime

import pytest

from app.modules.compliance.forecast import elapsed_months, linear_fit, project, year_forecast
from tests.compliance_helpers import calculated_workspace, customer, month_bill, ship

D = datetime.date


def test_run_rate_below_four_months():
    f = project([10.0, 10.0, 10.0], "tCO2", "tCO2")
    assert f.method == "run_rate" and f.months_used == 3
    assert f.central == pytest.approx(120.0) and f.linear is None
    assert f.low == f.high == f.central
    assert f.monthly_projected[3:] == [10.0] * 9


def test_linear_trend_from_four_months():
    f = project([1.0, 2.0, 3.0, 4.0], "tCO2", "tCO2")
    assert f.method == "linear"
    assert f.run_rate == pytest.approx(30.0)
    assert f.linear == pytest.approx(10.0 + sum(range(5, 13)))  # 78
    assert f.central == f.linear
    assert f.low == f.high == f.central  # perfect fit: no residual spread, no SEE band given


def test_linear_never_projects_negative_months():
    f = project([10.0, 7.0, 4.0, 1.0], "t", "t")
    assert all(v >= 0 for v in f.monthly_projected[4:])


def test_band_see_only_and_residual_spread():
    f = project([10.0, 10.0], "tCO2", "tCO2", see_ratio=(0.9, 1.1))
    assert f.low == pytest.approx(f.central * 0.9) and f.high == pytest.approx(f.central * 1.1)
    assert f.band_basis.startswith("SEE uncertainty only")
    g = project([10.0, 12.0, 9.0, 11.0, 10.0], "tCO2", "tCO2", see_ratio=(0.9, 1.1))
    _, _, s = linear_fit([10.0, 12.0, 9.0, 11.0, 10.0])
    spread = 1.645 * s * (7 ** 0.5)
    assert g.low == pytest.approx(g.central * 0.9 - spread)
    assert g.high == pytest.approx(g.central * 1.1 + spread)
    assert "residual spread" in g.band_basis


def test_no_data():
    assert project([], "t", "t").method == "none"


def test_elapsed_months():
    assert elapsed_months(2026, D(2026, 11, 29)) == 11
    assert elapsed_months(2026, D(2027, 2, 1)) == 12
    assert elapsed_months(2027, D(2026, 2, 1)) == 0


def test_year_forecast_pro_rates_missing_streams_and_says_so(db, workspace):
    share = 31 / 365
    month_bill(db, workspace.id, 2026, 1, "electricity", 250000.0 * share)
    month_bill(db, workspace.id, 2026, 1, "fuel", 15000.0 * share)
    month_bill(db, workspace.id, 2026, 2, "electricity", 250000.0 * 28 / 365)  # fuel missing
    calculated_workspace(db, workspace)  # bills change the passport hash: calculate after adding them
    c = customer(db, workspace.id)
    ship(db, workspace.id, c.id, 10.0, D(2026, 1, 10), "F1")
    ship(db, workspace.id, c.id, 10.0, D(2026, 2, 10), "F2")
    f = year_forecast(db, workspace.id, 2026, as_of=D(2026, 2, 28))
    assert f.label == "ESTIMATE"
    assert f.tco2.method == "run_rate" and f.tco2.months_used == 2
    assert f.tco2.pro_rated_months == [2]
    # all quantities follow the passport by days, so the year is close to the passport total
    assert f.tco2.central == pytest.approx(2.28507552 * 500 * (59 / 365) / 2 * 12, rel=1e-6)
    assert f.tco2.low < f.tco2.central < f.tco2.high
    assert f.shipped_t.central == pytest.approx(120.0)
    assert f.cbam_cost_eur.central > f.cbam_cost_eur.actual_to_date > 0
    assert any("pro-rated" in n for n in f.notes)
