"""Shipment ledger per EU customer (Priority 3, feature 1).

Customers and shipments are stored per workspace (the exporter's installation).
A shipment is pinned to the passport version current when it is recorded, with
that version's input hash, so its liability never moves when inputs change
later. Every create / update / delete writes an audit_log row.
"""

import datetime
from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from app.db.models import CustomerYearImports, EuCustomer, Shipment
from app.modules.audit.log import write_audit
from app.modules.gaps.register import get_workspace
from app.modules.review.status import sync_passport


class LedgerError(ValueError):
    """Invalid shipment or customer data (HTTP 400)."""


class DuplicateInvoice(LedgerError):
    """The invoice reference is already used in this workspace (HTTP 409)."""


class NotFound(LookupError):
    """Customer or shipment not found (HTTP 404)."""


def _customer_dict(c: EuCustomer) -> Dict:
    return {"name": c.name, "country": c.country, "eori": c.eori,
            "authorised_declarant": bool(c.authorised_declarant), "authorised_date": c.authorised_date}


def _shipment_dict(s: Shipment) -> Dict:
    return {"customer_id": s.customer_id, "cn_code": s.cn_code, "ship_date": s.ship_date, "tonnes": s.tonnes,
            "invoice_ref": s.invoice_ref, "status": s.status, "passport_version_id": s.passport_version_id,
            "input_hash": s.input_hash}


# ---------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------


def get_customer(db: Session, customer_id: int) -> EuCustomer:
    row = db.get(EuCustomer, customer_id)
    if row is None:
        raise NotFound(f"Customer {customer_id} not found.")
    return row


def list_customers(db: Session, workspace_id: str) -> List[EuCustomer]:
    return db.query(EuCustomer).filter_by(workspace_id=workspace_id).order_by(EuCustomer.id).all()


def other_imports(customer: EuCustomer) -> Dict[int, float]:
    return {row.year: row.other_known_cbam_imports_t for row in customer.other_imports}


def create_customer(db: Session, workspace_id: str, name: str, country: Optional[str] = None,
                    eori: Optional[str] = None, authorised_declarant: bool = False,
                    authorised_date: Optional[datetime.date] = None, actor: str = "user") -> EuCustomer:
    get_workspace(db, workspace_id)
    if not (name or "").strip():
        raise LedgerError("Customer name is required.")
    row = EuCustomer(workspace_id=workspace_id, name=name.strip(), country=country, eori=eori,
                     authorised_declarant=authorised_declarant, authorised_date=authorised_date)
    db.add(row)
    db.flush()
    write_audit(db, workspace_id=workspace_id, entity_type="eu_customer", entity_id=row.id, action="created",
                actor=actor, new_value=_customer_dict(row))
    return row


def update_customer(db: Session, customer_id: int, actor: str = "user", **changes) -> EuCustomer:
    row = get_customer(db, customer_id)
    old = _customer_dict(row)
    for key, value in changes.items():
        if value is not None:
            setattr(row, key, value.strip() if key == "name" else value)
    db.flush()
    write_audit(db, workspace_id=row.workspace_id, entity_type="eu_customer", entity_id=row.id, action="updated",
                actor=actor, old_value=old, new_value=_customer_dict(row))
    return row


def set_other_imports(db: Session, customer_id: int, year: int, tonnes: float, actor: str = "user") -> EuCustomer:
    if tonnes < 0:
        raise LedgerError("Other known imports cannot be negative.")
    customer = get_customer(db, customer_id)
    row = db.query(CustomerYearImports).filter_by(customer_id=customer_id, year=year).first()
    old = None if row is None else row.other_known_cbam_imports_t
    if row is None:
        row = CustomerYearImports(customer_id=customer_id, year=year, other_known_cbam_imports_t=tonnes)
        db.add(row)
    else:
        row.other_known_cbam_imports_t = tonnes
    db.flush()
    db.refresh(customer)
    write_audit(db, workspace_id=customer.workspace_id, entity_type="eu_customer", entity_id=customer.id,
                action="other_imports_set", actor=actor, old_value=old, new_value={"year": year, "tonnes": tonnes})
    return customer


def delete_customer(db: Session, customer_id: int, actor: str = "user") -> None:
    row = get_customer(db, customer_id)
    if row.shipments:
        raise LedgerError("Customer has shipments; delete them first.")
    write_audit(db, workspace_id=row.workspace_id, entity_type="eu_customer", entity_id=row.id, action="deleted",
                actor=actor, old_value=_customer_dict(row))
    db.delete(row)
    db.flush()


# ---------------------------------------------------------------------
# Shipments
# ---------------------------------------------------------------------


def get_shipment(db: Session, shipment_id: int) -> Shipment:
    row = db.get(Shipment, shipment_id)
    if row is None:
        raise NotFound(f"Shipment {shipment_id} not found.")
    return row


def list_shipments(db: Session, workspace_id: str, year: Optional[int] = None,
                   customer_id: Optional[int] = None) -> List[Shipment]:
    query = db.query(Shipment).filter_by(workspace_id=workspace_id)
    if customer_id is not None:
        query = query.filter_by(customer_id=customer_id)
    rows = query.order_by(Shipment.ship_date, Shipment.id).all()
    if year is not None:
        rows = [s for s in rows if s.ship_date.year == year]
    return rows


def _check_tonnes(tonnes: float) -> None:
    if tonnes is None or tonnes <= 0:
        raise LedgerError(f"Shipment tonnes must be greater than 0 (got {tonnes}).")


def _check_invoice(db: Session, workspace_id: str, invoice_ref: str, exclude_id: Optional[int] = None) -> None:
    query = db.query(Shipment).filter_by(workspace_id=workspace_id, invoice_ref=invoice_ref.strip())
    if exclude_id is not None:
        query = query.filter(Shipment.id != exclude_id)
    if query.first() is not None:
        raise DuplicateInvoice(f"Invoice reference '{invoice_ref}' is already used in this workspace.")


def create_shipment(db: Session, workspace_id: str, customer_id: int, ship_date: datetime.date, tonnes: float,
                    invoice_ref: str, cn_code: str = "7318 15 82", status: str = "planned",
                    actor: str = "user") -> Shipment:
    get_workspace(db, workspace_id)
    customer = get_customer(db, customer_id)
    if customer.workspace_id != workspace_id:
        raise LedgerError("Customer belongs to another workspace.")
    _check_tonnes(tonnes)
    if not (invoice_ref or "").strip():
        raise LedgerError("Invoice reference is required.")
    _check_invoice(db, workspace_id, invoice_ref)
    version = sync_passport(db, workspace_id)
    row = Shipment(workspace_id=workspace_id, customer_id=customer_id, cn_code=cn_code, ship_date=ship_date,
                   tonnes=float(tonnes), invoice_ref=invoice_ref.strip(), status=status,
                   passport_version_id=version.id, input_hash=version.input_hash)
    db.add(row)
    db.flush()
    write_audit(db, workspace_id=workspace_id, entity_type="shipment", entity_id=row.id, action="created",
                actor=actor, new_value=_shipment_dict(row))
    return row


def update_shipment(db: Session, shipment_id: int, actor: str = "user", **changes) -> Shipment:
    row = get_shipment(db, shipment_id)
    old = _shipment_dict(row)
    if changes.get("tonnes") is not None:
        _check_tonnes(changes["tonnes"])
    if changes.get("invoice_ref") is not None:
        _check_invoice(db, row.workspace_id, changes["invoice_ref"], exclude_id=row.id)
        changes["invoice_ref"] = changes["invoice_ref"].strip()
    for key, value in changes.items():
        if value is not None:
            setattr(row, key, value)
    db.flush()
    write_audit(db, workspace_id=row.workspace_id, entity_type="shipment", entity_id=row.id, action="updated",
                actor=actor, old_value=old, new_value=_shipment_dict(row))
    return row


def delete_shipment(db: Session, shipment_id: int, actor: str = "user") -> None:
    row = get_shipment(db, shipment_id)
    write_audit(db, workspace_id=row.workspace_id, entity_type="shipment", entity_id=row.id, action="deleted",
                actor=actor, old_value=_shipment_dict(row))
    db.delete(row)
    db.flush()


def running_totals(db: Session, workspace_id: str) -> List[Dict]:
    """Tonnes per customer per calendar year, split shipped / planned."""
    totals: Dict[tuple, Dict] = {}
    for s in list_shipments(db, workspace_id):
        key = (s.customer_id, s.ship_date.year)
        entry = totals.setdefault(key, {"customer_id": s.customer_id, "year": s.ship_date.year,
                                        "shipped_t": 0.0, "planned_t": 0.0, "shipments": 0})
        entry["shipped_t" if s.status == "shipped" else "planned_t"] += s.tonnes
        entry["shipments"] += 1
    return [totals[k] for k in sorted(totals)]
