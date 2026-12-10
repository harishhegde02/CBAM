"""Shipment ledger: validation, duplicate invoices per workspace, pinning, audit log."""

import datetime

import pytest

from app.db.models import AuditLog
from app.modules.compliance import ledger
from app.modules.gaps.register import get_or_create_workspace
from tests.compliance_helpers import calculated_workspace, customer, ship

D = datetime.date


def test_rejects_zero_and_negative_tonnes(db, workspace):
    c = customer(db, workspace.id)
    for bad in (0.0, -5.0):
        with pytest.raises(ledger.LedgerError):
            ledger.create_shipment(db, workspace.id, c.id, D(2026, 1, 5), bad, f"INV{bad}")


def test_duplicate_invoice_rejected_within_workspace_only(db, workspace):
    c = customer(db, workspace.id)
    ship(db, workspace.id, c.id, 5.0, D(2026, 1, 5), "INV-1")
    with pytest.raises(ledger.DuplicateInvoice):
        ledger.create_shipment(db, workspace.id, c.id, D(2026, 2, 5), 3.0, "INV-1")
    other = get_or_create_workspace(db, "WS-OTHER")
    db.commit()
    c2 = customer(db, other.id, "Other buyer")
    assert ship(db, other.id, c2.id, 5.0, D(2026, 1, 5), "INV-1").id is not None


def test_update_to_duplicate_invoice_rejected(db, workspace):
    c = customer(db, workspace.id)
    ship(db, workspace.id, c.id, 5.0, D(2026, 1, 5), "INV-1")
    s2 = ship(db, workspace.id, c.id, 5.0, D(2026, 1, 6), "INV-2")
    with pytest.raises(ledger.DuplicateInvoice):
        ledger.update_shipment(db, s2.id, invoice_ref="INV-1")
    with pytest.raises(ledger.LedgerError):
        ledger.update_shipment(db, s2.id, tonnes=-1.0)


def test_shipment_pinned_to_passport_version(db, workspace):
    calculated_workspace(db, workspace)
    c = customer(db, workspace.id)
    s = ship(db, workspace.id, c.id, 5.0, D(2026, 1, 5), "INV-1")
    from app.modules.review.status import current_version

    v = current_version(db, workspace.id)
    assert s.passport_version_id == v.id and s.input_hash == v.input_hash


def test_every_change_is_audit_logged(db, workspace):
    c = customer(db, workspace.id)
    s = ship(db, workspace.id, c.id, 5.0, D(2026, 1, 5), "INV-1")
    ledger.update_shipment(db, s.id, tonnes=6.0, actor="asha")
    ledger.update_customer(db, c.id, authorised_declarant=True, actor="asha")
    ledger.set_other_imports(db, c.id, 2026, 12.0)
    ledger.delete_shipment(db, s.id, actor="asha")
    ledger.delete_customer(db, c.id, actor="asha")
    db.commit()
    rows = db.query(AuditLog).filter(AuditLog.entity_type.in_(["shipment", "eu_customer"])).all()
    actions = [(r.entity_type, r.action) for r in rows]
    for expected in [("eu_customer", "created"), ("shipment", "created"), ("shipment", "updated"),
                     ("eu_customer", "updated"), ("eu_customer", "other_imports_set"), ("shipment", "deleted"),
                     ("eu_customer", "deleted")]:
        assert expected in actions
    updated = next(r for r in rows if r.entity_type == "shipment" and r.action == "updated")
    assert '"tonnes": 5.0' in updated.old_value and '"tonnes": 6.0' in updated.new_value


def test_customer_with_shipments_cannot_be_deleted(db, workspace):
    c = customer(db, workspace.id)
    ship(db, workspace.id, c.id, 5.0, D(2026, 1, 5), "INV-1")
    with pytest.raises(ledger.LedgerError):
        ledger.delete_customer(db, c.id)


def test_running_totals(db, workspace):
    c = customer(db, workspace.id)
    ship(db, workspace.id, c.id, 5.0, D(2026, 1, 5), "I1")
    ship(db, workspace.id, c.id, 7.0, D(2026, 3, 5), "I2", status="planned")
    ship(db, workspace.id, c.id, 2.0, D(2027, 1, 5), "I3")
    totals = ledger.running_totals(db, workspace.id)
    assert totals == [
        {"customer_id": c.id, "year": 2026, "shipped_t": 5.0, "planned_t": 7.0, "shipments": 2},
        {"customer_id": c.id, "year": 2027, "shipped_t": 2.0, "planned_t": 0.0, "shipments": 1},
    ]
