"""50 t de minimis threshold: levels, crossing at exactly 50 t, planned-shipment check."""

import datetime

from app.modules.compliance.thresholds import (
    CROSSING_TEMPLATE,
    check_planned_shipment,
    counts_towards_threshold,
    exceeds,
    level_for,
    workspace_thresholds,
)
from app.modules.compliance.ledger import set_other_imports
from tests.compliance_helpers import customer, ship

D = datetime.date


def test_levels_from_config():
    assert level_for(34.99) is None
    assert level_for(35.0) == "info"  # 70 %
    assert level_for(44.99) == "info"
    assert level_for(45.0) == "warning"  # 90 %
    assert level_for(49.99) == "warning"
    assert level_for(50.0) == "critical"  # 100 %


def test_exactly_50_is_critical_but_not_exceeded():
    assert not exceeds(50.0)
    assert exceeds(50.001)


def test_electricity_and_hydrogen_do_not_count():
    assert counts_towards_threshold("7318 15 82")
    assert not counts_towards_threshold("2716 00 00")
    assert not counts_towards_threshold("2804 10 00")


def test_running_totals_and_levels(db, workspace):
    a = customer(db, workspace.id, "A")
    b = customer(db, workspace.id, "B")
    ship(db, workspace.id, a.id, 20.0, D(2026, 2, 1), "A1")
    ship(db, workspace.id, a.id, 16.0, D(2026, 3, 1), "A2")
    ship(db, workspace.id, b.id, 50.0, D(2026, 4, 1), "B1")
    ship(db, workspace.id, b.id, 9.0, D(2025, 4, 1), "B0")  # other year
    rows = {r.customer_name: r for r in workspace_thresholds(db, workspace.id, 2026)}
    assert rows["A"].shipped_t == 36.0 and rows["A"].level == "info"
    assert rows["B"].shipped_t == 50.0 and rows["B"].level == "critical"
    assert not rows["B"].exceeded
    assert all(a.code != "not_authorised" for a in rows["B"].alerts)


def test_crossing_without_authorisation_is_critical(db, workspace):
    c = customer(db, workspace.id, "C")
    ship(db, workspace.id, c.id, 30.0, D(2026, 2, 1), "C1")
    ship(db, workspace.id, c.id, 22.0, D(2026, 6, 10), "C2")
    row = workspace_thresholds(db, workspace.id, 2026)[0]
    assert row.exceeded and row.crossing_date == D(2026, 6, 10)
    codes = {(a.code, a.level) for a in row.alerts}
    assert ("not_authorised", "critical") in codes


def test_other_known_imports_count(db, workspace):
    c = customer(db, workspace.id, "C", authorised=True, authorised_date=D(2026, 1, 1))
    set_other_imports(db, c.id, 2026, 40.0)
    ship(db, workspace.id, c.id, 6.0, D(2026, 2, 1), "C1")
    row = workspace_thresholds(db, workspace.id, 2026)[0]
    assert row.shipped_t == 6.0 and row.other_known_t == 40.0
    assert row.buyer_total_known_t == 46.0 and row.level == "warning"


def test_late_authorisation_is_critical(db, workspace):
    c = customer(db, workspace.id, "Late", authorised=True, authorised_date=D(2026, 9, 1))
    ship(db, workspace.id, c.id, 51.0, D(2026, 5, 1), "L1")
    row = workspace_thresholds(db, workspace.id, 2026)[0]
    assert any(a.code == "late_authorisation" and a.level == "critical" for a in row.alerts)


def test_check_planned_shipment_crossing_message(db, workspace):
    c = customer(db, workspace.id, "Buyer GmbH")
    ship(db, workspace.id, c.id, 46.0, D(2026, 3, 1), "X1")
    result = check_planned_shipment(db, workspace.id, c.id, D(2026, 11, 1), 6.0)
    assert result.before_t == 46.0 and result.after_t == 52.0
    assert result.crosses_threshold
    assert result.message == CROSSING_TEMPLATE.format(buyer="Buyer GmbH", total=52.0, year=2026)
    assert "authorised declarant first" in result.message
    assert result.alerts[0].level == "critical"


def test_check_planned_shipment_to_exactly_50_does_not_cross(db, workspace):
    c = customer(db, workspace.id, "Edge")
    ship(db, workspace.id, c.id, 46.0, D(2026, 3, 1), "E1")
    result = check_planned_shipment(db, workspace.id, c.id, D(2026, 11, 1), 4.0)
    assert result.after_t == 50.0 and not result.crosses_threshold
    assert result.level_after == "critical"
    later = check_planned_shipment(db, workspace.id, c.id, D(2026, 11, 1), 4.001)
    assert later.crosses_threshold


def test_planned_shipments_count_in_check_and_warn(db, workspace):
    c = customer(db, workspace.id, "P")
    ship(db, workspace.id, c.id, 40.0, D(2026, 3, 1), "P1")
    ship(db, workspace.id, c.id, 12.0, D(2026, 12, 1), "P2", status="planned")
    row = workspace_thresholds(db, workspace.id, 2026)[0]
    assert row.buyer_total_known_t == 40.0 and row.projected_t == 52.0
    assert any(a.code == "planned_crossing" for a in row.alerts)
    assert check_planned_shipment(db, workspace.id, c.id, D(2026, 12, 5), 1.0).before_t == 52.0
