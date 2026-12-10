"""CBAM compliance monitor API (Priority 3).

Customers and shipments, 50 t threshold checks, certificate liability, penalty
simulator, SEE target / carbon budget, year-end forecast, bill anomalies,
deadlines and notifications. Cost and penalty figures are labelled ESTIMATE.
"""

import datetime
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import MonthlyProduction
from app.modules.compliance import anomalies as anomaly_mod
from app.modules.compliance import budget as budget_mod
from app.modules.compliance import deadlines as deadline_mod
from app.modules.compliance import ledger
from app.modules.compliance.forecast import year_forecast
from app.modules.compliance.liability import liability_summary
from app.modules.compliance.penalty import estimate_penalty
from app.modules.compliance.summary import build_summary
from app.modules.compliance.thresholds import check_planned_shipment, workspace_thresholds
from app.modules.gaps.register import WorkspaceNotFound
from app.schemas.compliance import (
    CustomerCreate,
    CustomerRead,
    CustomerUpdate,
    DismissRequest,
    MonthlyProductionEntry,
    NotificationRead,
    OtherImportsUpdate,
    PenaltyRequest,
    SettingsUpdate,
    ShipmentCheckRequest,
    ShipmentCreate,
    ShipmentRead,
    ShipmentUpdate,
)

router = APIRouter(prefix="/compliance", tags=["CBAM Compliance Monitor"])


def _year(year: Optional[int]) -> int:
    return year or datetime.date.today().year


def _customer(row) -> CustomerRead:
    return CustomerRead(id=row.id, workspace_id=row.workspace_id, name=row.name, country=row.country, eori=row.eori,
                        authorised_declarant=bool(row.authorised_declarant), authorised_date=row.authorised_date,
                        other_known_imports=ledger.other_imports(row))


class _Errors:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            return False
        if issubclass(exc_type, ledger.DuplicateInvoice):
            raise HTTPException(status_code=409, detail=str(exc))
        if issubclass(exc_type, (KeyError, IndexError)):
            return False
        if issubclass(exc_type, (ledger.NotFound, WorkspaceNotFound, LookupError)):
            raise HTTPException(status_code=404, detail=str(exc))
        if issubclass(exc_type, (ledger.LedgerError, anomaly_mod.AnomalyError, ValueError)):
            raise HTTPException(status_code=400, detail=str(exc))
        return False


def _idempotent(db: Session, fn, *args):
    """Runs a compute-and-store call; if a parallel request stored the same row first, retry once."""
    try:
        return fn(db, *args)
    except IntegrityError:
        db.rollback()
        return fn(db, *args)


# ---------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------


@router.get("/customers")
def get_customers(workspace_id: str, db: Session = Depends(get_db)):
    return [_customer(c) for c in ledger.list_customers(db, workspace_id)]


@router.post("/customers", status_code=201)
def post_customer(body: CustomerCreate, db: Session = Depends(get_db)):
    with _Errors():
        row = ledger.create_customer(db, body.workspace_id, body.name, body.country, body.eori,
                                     body.authorised_declarant, body.authorised_date, body.actor)
    db.commit()
    return _customer(row)


@router.patch("/customers/{customer_id}")
def patch_customer(customer_id: int, body: CustomerUpdate, db: Session = Depends(get_db)):
    with _Errors():
        row = ledger.update_customer(db, customer_id, actor=body.actor,
                                     **body.model_dump(exclude={"actor"}, exclude_unset=True))
    db.commit()
    return _customer(row)


@router.put("/customers/{customer_id}/other-imports")
def put_other_imports(customer_id: int, body: OtherImportsUpdate, db: Session = Depends(get_db)):
    with _Errors():
        row = ledger.set_other_imports(db, customer_id, body.year, body.other_known_cbam_imports_t, body.actor)
    db.commit()
    return _customer(row)


@router.delete("/customers/{customer_id}", status_code=204)
def delete_customer(customer_id: int, actor: str = "user", db: Session = Depends(get_db)):
    with _Errors():
        ledger.delete_customer(db, customer_id, actor)
    db.commit()


# ---------------------------------------------------------------------
# Shipments
# ---------------------------------------------------------------------


@router.get("/shipments")
def get_shipments(workspace_id: str, year: Optional[int] = None, customer_id: Optional[int] = None,
                  db: Session = Depends(get_db)):
    return [ShipmentRead.model_validate(s) for s in ledger.list_shipments(db, workspace_id, year, customer_id)]


@router.get("/shipments/totals")
def get_totals(workspace_id: str, db: Session = Depends(get_db)):
    return ledger.running_totals(db, workspace_id)


@router.post("/shipments/check")
def post_check(body: ShipmentCheckRequest, db: Session = Depends(get_db)):
    with _Errors():
        result = check_planned_shipment(db, body.workspace_id, body.customer_id, body.ship_date, body.tonnes,
                                        body.cn_code)
    return result


@router.post("/shipments", status_code=201)
def post_shipment(body: ShipmentCreate, db: Session = Depends(get_db)):
    with _Errors():
        check = None
        if body.tonnes > 0:
            check = check_planned_shipment(db, body.workspace_id, body.customer_id, body.ship_date, body.tonnes,
                                           body.cn_code)
        row = ledger.create_shipment(db, body.workspace_id, body.customer_id, body.ship_date, body.tonnes,
                                     body.invoice_ref, body.cn_code, body.status, body.actor)
    db.commit()
    return {"shipment": ShipmentRead.model_validate(row), "check": check}


@router.patch("/shipments/{shipment_id}")
def patch_shipment(shipment_id: int, body: ShipmentUpdate, db: Session = Depends(get_db)):
    with _Errors():
        row = ledger.update_shipment(db, shipment_id, actor=body.actor,
                                     **body.model_dump(exclude={"actor"}, exclude_unset=True))
    db.commit()
    return ShipmentRead.model_validate(row)


@router.delete("/shipments/{shipment_id}", status_code=204)
def delete_shipment(shipment_id: int, actor: str = "user", db: Session = Depends(get_db)):
    with _Errors():
        ledger.delete_shipment(db, shipment_id, actor)
    db.commit()


# ---------------------------------------------------------------------
# Thresholds, liability, budget, forecast, summary
# ---------------------------------------------------------------------


@router.get("/thresholds")
def get_thresholds(workspace_id: str, year: Optional[int] = None, db: Session = Depends(get_db)):
    return workspace_thresholds(db, workspace_id, _year(year))


@router.get("/liability")
def get_liability(workspace_id: str, year: Optional[int] = None, db: Session = Depends(get_db)):
    with _Errors():
        return liability_summary(db, workspace_id, _year(year))


@router.get("/forecast")
def get_forecast(workspace_id: str, year: Optional[int] = None, as_of: Optional[datetime.date] = None,
                 db: Session = Depends(get_db)):
    with _Errors():
        return year_forecast(db, workspace_id, _year(year), as_of)


@router.get("/summary")
def get_summary(workspace_id: str, year: Optional[int] = None, today: Optional[datetime.date] = None,
                db: Session = Depends(get_db)):
    with _Errors():
        payload = _idempotent(db, build_summary, workspace_id, _year(year), today)
    db.commit()
    return payload


@router.get("/settings")
def get_settings(workspace_id: str, year: Optional[int] = None, db: Session = Depends(get_db)):
    row = budget_mod.get_settings(db, workspace_id, _year(year))
    if row is None:
        return {"workspace_id": workspace_id, "year": _year(year), "target_see": None, "annual_budget_tco2": None,
                "benchmark_tco2_per_t": 0.0, "cscf": 1.0, "carbon_price_paid_eur_per_t": 0.0}
    return {"workspace_id": workspace_id, "year": row.year, "target_see": row.target_see,
            "annual_budget_tco2": row.annual_budget_tco2, "benchmark_tco2_per_t": row.benchmark_tco2_per_t,
            "cscf": row.cscf, "carbon_price_paid_eur_per_t": row.carbon_price_paid_eur_per_t}


@router.put("/settings")
def put_settings(body: SettingsUpdate, db: Session = Depends(get_db)):
    with _Errors():
        budget_mod.save_settings(db, body.workspace_id, body.year, body.actor,
                                 **body.model_dump(exclude={"workspace_id", "year", "actor"}))
    db.commit()
    return get_settings(body.workspace_id, body.year, db)


def _production_rows(db: Session, workspace_id: str, year: int):
    rows = db.query(MonthlyProduction).filter_by(workspace_id=workspace_id, year=year).order_by(MonthlyProduction.month)
    return [{"year": r.year, "month": r.month, "product_t": r.product_t, "wire_rod_t": r.wire_rod_t,
             "installation_t": r.installation_t} for r in rows]


@router.get("/production")
def get_production(workspace_id: str, year: Optional[int] = None, db: Session = Depends(get_db)):
    return _production_rows(db, workspace_id, _year(year))


@router.put("/production")
def put_production(body: MonthlyProductionEntry, db: Session = Depends(get_db)):
    with _Errors():
        budget_mod.save_production(db, body.workspace_id, body.year, body.month, body.product_t, body.wire_rod_t,
                                   body.installation_t, body.actor)
    db.commit()
    return _production_rows(db, body.workspace_id, body.year)


@router.delete("/production", status_code=204)
def delete_production(workspace_id: str, year: int, month: int, actor: str = "user", db: Session = Depends(get_db)):
    with _Errors():
        budget_mod.delete_production(db, workspace_id, year, month, actor)
    db.commit()


# ---------------------------------------------------------------------
# Penalty
# ---------------------------------------------------------------------


@router.post("/penalty-estimate")
def post_penalty(body: PenaltyRequest, db: Session = Depends(get_db)):
    due = body.certificates_due
    if due is None:
        if not body.workspace_id:
            raise HTTPException(status_code=400, detail="Give certificates_due or a workspace_id to use its liability.")
        with _Errors():
            due = liability_summary(db, body.workspace_id, _year(body.year)).year_total.certificates
    with _Errors():
        return estimate_penalty(due, body.pct_not_surrendered, body.authorised, body.certificate_price_eur,
                                body.inflation_index)


# ---------------------------------------------------------------------
# Anomalies, deadlines, notifications
# ---------------------------------------------------------------------


@router.get("/anomalies")
def get_anomalies(workspace_id: str, include_dismissed: bool = True, db: Session = Depends(get_db)):
    with _Errors():
        report = _idempotent(db, anomaly_mod.scan, workspace_id, include_dismissed)
    db.commit()
    return report


@router.post("/anomalies/{anomaly_id}/dismiss")
def post_dismiss(anomaly_id: int, body: DismissRequest, db: Session = Depends(get_db)):
    with _Errors():
        result = anomaly_mod.dismiss(db, anomaly_id, body.reason, body.actor)
    db.commit()
    return result


@router.get("/deadlines")
def get_deadlines(workspace_id: str, year: Optional[int] = None, today: Optional[datetime.date] = None,
                  db: Session = Depends(get_db)):
    with _Errors():
        return deadline_mod.compute_deadlines(db, workspace_id, _year(year), today)


@router.get("/notifications")
def get_notifications(workspace_id: str, year: Optional[int] = None, unread_only: bool = False,
                      today: Optional[datetime.date] = None, db: Session = Depends(get_db)):
    """Computes alerts and deadlines, stores new notifications (idempotent) and lists them."""
    with _Errors():
        _idempotent(db, build_summary, workspace_id, _year(year), today)
    db.commit()
    return [NotificationRead.model_validate(n) for n in deadline_mod.list_notifications(db, workspace_id, unread_only)]


class ReadRequest(BaseModel):
    actor: str = "user"


@router.post("/notifications/{notification_id}/read")
def post_read(notification_id: int, body: Optional[ReadRequest] = None, db: Session = Depends(get_db)):
    with _Errors():
        row = deadline_mod.mark_read(db, notification_id, (body or ReadRequest()).actor)
    db.commit()
    return NotificationRead.model_validate(row)
