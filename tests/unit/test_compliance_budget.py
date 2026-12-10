"""SEE target / carbon budget: month splitting, incomplete months, production basis."""

import datetime

import pytest

from app.db.models import AuditLog
from app.modules.compliance.budget import (
    ENGINE_SEE,
    ESTIMATED_SEE,
    BillPeriod,
    budget_status,
    monthly_rows,
    save_production,
    save_settings,
    split_by_month,
)
from tests.compliance_helpers import BENCH_SEE, calculated_workspace, month_bill

D = datetime.date
REL = 1e-9


def _bill(start, end, qty, stream="electricity"):
    return BillPeriod(document_id=1, filename="b.pdf", stream=stream, start=start, end=end, quantity=qty, unit="MWh")


def test_bill_split_across_months_by_days():
    months = split_by_month([_bill(D(2026, 1, 15), D(2026, 2, 14), 31.0)], 2026)
    assert months[1].quantities["electricity"] == pytest.approx(17.0)
    assert months[2].quantities["electricity"] == pytest.approx(14.0)
    assert months[1].covered_days["electricity"] == 17
    assert months[3].quantities == {}


def test_bill_from_previous_year_only_counts_its_share():
    months = split_by_month([_bill(D(2025, 12, 17), D(2026, 1, 15), 30.0)], 2026)
    assert months[1].quantities["electricity"] == pytest.approx(15.0)


def _jan_bills(db, ws, share=31 / 365):
    month_bill(db, ws.id, 2026, 1, "electricity", 250000.0 * share)
    month_bill(db, ws.id, 2026, 1, "fuel", 15000.0 * share)


def test_month_without_production_entry_is_estimated(db, workspace):
    calculated_workspace(db, workspace)
    _jan_bills(db, workspace)
    rows, _, _ = monthly_rows(db, workspace.id, 2026)
    jan = rows[0]
    assert jan.status == "complete" and jan.production_source == "pro_rated"
    assert jan.see_basis == ESTIMATED_SEE
    # every quantity scaled by the same 31/365 share, so the SEE equals the annual benchmark
    assert jan.see_tco2_per_t == pytest.approx(BENCH_SEE, rel=REL)
    assert jan.tco2 == pytest.approx(BENCH_SEE * 500 * 31 / 365, rel=REL)
    assert jan.energy_tco2 + jan.precursor_tco2 == pytest.approx(jan.tco2, rel=REL)


def test_month_with_production_entry_runs_engine(db, workspace):
    calculated_workspace(db, workspace)
    _jan_bills(db, workspace)
    share = 31 / 365
    save_production(db, workspace.id, 2026, 1, product_t=500 * share, wire_rod_t=520 * share,
                    installation_t=625 * share)
    rows, _, _ = monthly_rows(db, workspace.id, 2026)
    assert rows[0].see_basis == ENGINE_SEE and rows[0].production_source == "monthly_entry"
    assert rows[0].see_tco2_per_t == pytest.approx(BENCH_SEE, rel=REL)
    save_production(db, workspace.id, 2026, 1, product_t=500 * share * 2, wire_rod_t=520 * share * 2,
                    installation_t=625 * share * 2)
    rows, _, _ = monthly_rows(db, workspace.id, 2026)
    # double output with the same energy: energy part per tonne halves, precursor part stays
    assert rows[0].see_tco2_per_t < BENCH_SEE
    assert db.query(AuditLog).filter_by(entity_type="monthly_production", action="updated").count() == 1


def test_missing_stream_marks_month_incomplete(db, workspace):
    calculated_workspace(db, workspace)
    _jan_bills(db, workspace)
    month_bill(db, workspace.id, 2026, 2, "electricity", 18000.0)  # no fuel bill in Feb
    month_bill(db, workspace.id, 2026, 3, "electricity", 9000.0, start=D(2026, 3, 1), end=D(2026, 3, 20))
    month_bill(db, workspace.id, 2026, 3, "fuel", 1200.0)
    rows, _, _ = monthly_rows(db, workspace.id, 2026)
    feb, mar = rows[1], rows[2]
    assert feb.status == "incomplete" and feb.missing_streams == ["fuel:furnace_oil (no bill)"]
    assert feb.tco2 is None and feb.see_tco2_per_t is None  # not silently pro-rated
    assert mar.status == "incomplete" and mar.missing_streams == ["electricity (20/31 days)"]
    status = budget_status(db, workspace.id, 2026)
    assert status.complete_months == 1
    assert status.cumulative_tco2 == pytest.approx(rows[0].tco2, rel=REL)
    assert any("Incomplete months" in n for n in status.notes)


def test_target_and_budget_alerts(db, workspace):
    calculated_workspace(db, workspace)
    _jan_bills(db, workspace)
    save_settings(db, workspace.id, 2026, target_see=2.2, annual_budget_tco2=1000.0)
    status = budget_status(db, workspace.id, 2026, projected_annual_tco2=1142.5)
    codes = {a.code for a in status.alerts}
    assert codes == {"see_above_target", "budget_exceeded"}
    assert status.months[0].above_target is True
    assert "estimated" in next(a.message for a in status.alerts if a.code == "see_above_target")
    save_settings(db, workspace.id, 2026, target_see=2.5, annual_budget_tco2=2000.0)
    assert budget_status(db, workspace.id, 2026, projected_annual_tco2=1142.5).alerts == []


def test_incomplete_passport_gives_no_monthly_tco2(db):
    from app.modules.gaps.register import get_or_create_workspace

    ws = get_or_create_workspace(db, "WS-EMPTY")
    db.commit()
    month_bill(db, ws.id, 2026, 1, "electricity", 20000.0)
    rows, notes, base = monthly_rows(db, ws.id, 2026)
    assert base is None and rows[0].tco2 is None
    assert any("incomplete" in n for n in notes)
