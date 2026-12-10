"""Bill anomaly detection: spike flagged, normal data not, history check, dismissal."""

import datetime

import pytest

from app.db.models import AnomalyFlag, AuditLog, ExtractedFieldAudit
from app.modules.compliance.anomalies import AnomalyError, detect, dismiss, scan
from tests.compliance_helpers import month_bill

D = datetime.date


def test_spike_is_flagged_and_next_period_is_not():
    values = [10.0, 10.5, 9.8, 10.2, 25.0, 10.1, 9.9]
    out = detect(values, "MWh/day")
    assert [o["flagged"] for o in out] == [False, False, False, False, True, False, False]
    assert out[4]["z"] > 3.5 and out[4]["median"] == pytest.approx(10.1)
    assert len(out[4]["reasons"]) == 2  # z-score and +% change


def test_normal_data_not_flagged():
    out = detect([10.0, 11.0, 9.5, 10.5, 10.2, 9.8, 10.9], "MWh/day")
    assert not any(o["flagged"] for o in out)


def test_large_step_flagged_by_change_rule_when_mad_is_zero():
    out = detect([10.0, 10.0, 10.0, 10.0, 20.0], "L/day")
    assert out[4]["z"] is None and out[4]["flagged"]
    assert "+100%" in out[4]["reasons"][0]


def test_fewer_than_four_periods_are_never_flagged():
    assert not any(o["flagged"] for o in detect([10.0, 10.0, 50.0], "x"))


def test_scan_reports_not_enough_history(db, workspace):
    for m in (1, 2, 3):
        month_bill(db, workspace.id, 2026, m, "electricity", 20000.0)
    report = scan(db, workspace.id)
    assert report.streams[0].status == "not_enough_history"
    assert "at least 4" in report.streams[0].message
    assert report.anomalies == []


def _spike_history(db, workspace):
    values = [20000, 20500, 19800, 20200, 46000, 20100, 19900]
    return [month_bill(db, workspace.id, 2026, m, "electricity", v) for m, v in zip(range(1, 8), values)]


def test_scan_flags_spike_with_explanation(db, workspace):
    docs = _spike_history(db, workspace)
    report = scan(db, workspace.id)
    assert report.streams[0].status == "ok"
    assert len(report.anomalies) == 1
    a = report.anomalies[0]
    assert a.document_id == docs[4].id and a.stream == "electricity"
    assert a.metric == "MWh/day" and a.z_score > 3.5 and a.value > a.median
    assert any("median" in r for r in a.reasons)
    scan(db, workspace.id)
    assert db.query(AnomalyFlag).count() == 1  # idempotent


def test_dismiss_is_audited_and_data_unchanged(db, workspace):
    docs = _spike_history(db, workspace)
    flag = scan(db, workspace.id).anomalies[0]
    before = db.query(ExtractedFieldAudit).filter_by(document_hash=docs[4].document_hash).one().effective_value
    with pytest.raises(AnomalyError):
        dismiss(db, flag.id, "", "asha")
    result = dismiss(db, flag.id, "Second shift started in May", "Asha")
    db.commit()
    assert result.status == "dismissed" and result.dismissed_by == "Asha"
    assert scan(db, workspace.id).anomalies[0].status == "dismissed"
    assert scan(db, workspace.id, include_dismissed=False).anomalies == []
    audit = db.query(AuditLog).filter_by(entity_type="anomaly", action="dismissed").one()
    assert audit.reason == "Second shift started in May" and audit.actor == "Asha"
    after = db.query(ExtractedFieldAudit).filter_by(document_hash=docs[4].document_hash).one().effective_value
    assert before == after
    with pytest.raises(AnomalyError):
        dismiss(db, flag.id, "again", "Asha")


def test_per_tonne_uses_monthly_production(db, workspace):
    from app.modules.compliance.budget import save_production

    for m, v in zip(range(1, 6), [20000, 20000, 20000, 20000, 20000]):
        month_bill(db, workspace.id, 2026, m, "electricity", v)
        save_production(db, workspace.id, 2026, m, product_t=40.0 if m != 5 else 10.0)
    flags = scan(db, workspace.id).anomalies
    assert len(flags) == 1 and flags[0].metric == "MWh/t product"
