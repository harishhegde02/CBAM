"""One-call compliance summary: thresholds, liability, budget, forecast, alerts."""

import datetime
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.modules.compliance.anomalies import scan
from app.modules.compliance.budget import budget_status
from app.modules.compliance.deadlines import compute_deadlines, sync_notifications
from app.modules.compliance.forecast import year_forecast
from app.modules.compliance.liability import NO_SEE_WARNING, liability_summary
from app.modules.compliance.thresholds import workspace_thresholds
from app.schemas.compliance import Alert

LEVEL_ORDER = {"critical": 0, "warning": 1, "info": 2}


def build_summary(db: Session, workspace_id: str, year: int, today: Optional[datetime.date] = None) -> Dict[str, Any]:
    today = today or datetime.date.today()
    thresholds = workspace_thresholds(db, workspace_id, year)
    liability = liability_summary(db, workspace_id, year)
    forecast = year_forecast(db, workspace_id, year, as_of=today)
    budget = budget_status(db, workspace_id, year, projected_annual_tco2=forecast.tco2.central)
    anomalies = scan(db, workspace_id)
    deadlines = compute_deadlines(db, workspace_id, year, today)

    alerts: List[Alert] = [a for t in thresholds for a in t.alerts]
    for line in liability.shipments:
        if NO_SEE_WARNING in line.warnings:
            alerts.append(Alert(code="no_see", level="warning", entity=f"shipment:{line.shipment_id}",
                                customer_id=line.customer_id,
                                message=f"Shipment {line.invoice_ref}: no SEE - liability unknown."))
    alerts += budget.alerts
    open_anomalies = [a for a in anomalies.anomalies if a.status == "open"]
    if open_anomalies:
        alerts.append(Alert(code="bill_anomalies", level="info", entity=f"anomalies:{len(open_anomalies)}",
                            message=f"{len(open_anomalies)} bill period(s) look unusual; review or dismiss them."))
    alerts.sort(key=lambda a: LEVEL_ORDER[a.level])
    sync_notifications(db, workspace_id, year, alerts, deadlines, today)
    return {
        "year": year,
        "as_of": today,
        "label": "ESTIMATE",
        "alerts": [a.model_dump() for a in alerts],
        "thresholds": [t.model_dump() for t in thresholds],
        "liability": liability.model_dump(),
        "budget": budget.model_dump(),
        "forecast": forecast.model_dump(),
        "anomalies": anomalies.model_dump(),
        "deadlines": [d.model_dump() for d in deadlines],
    }
