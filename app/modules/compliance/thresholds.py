"""50 t de minimis threshold per EU importer and calendar year (Priority 3, feature 2).

The exporter only sees its own shipments to a buyer. The buyer's total is
"your shipments + the buyer's other CBAM imports you know of" (entered by the
user), so it is a lower bound of the real total.

Levels (share of the threshold, in config): info >= 70 %, warning >= 90 %,
critical >= 100 %. The threshold is *exceeded* when the total is strictly above
50 t: from then on all the buyer's CBAM imports of that year are liable and it
must already be an authorised CBAM declarant. Alert texts are fixed templates.
"""

import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import EuCustomer, Shipment
from app.modules.compliance.ledger import get_customer, list_customers, list_shipments, other_imports
from app.schemas.compliance import Alert, CustomerThreshold, ShipmentCheckResult

CROSSING_TEMPLATE = ("This shipment takes {buyer} to {total:.2f} t in {year}; all its {year} CBAM imports become "
                     "liable and it must be an authorised declarant first.")
NOT_AUTHORISED_TEMPLATE = ("{buyer} is above the {threshold:g} t threshold in {year} ({total:.2f} t known) and is not "
                           "marked as an authorised CBAM declarant.")
LATE_AUTH_TEMPLATE = ("{buyer} crossed the {threshold:g} t threshold on {crossed} but its authorisation is dated "
                      "{authorised}; it must be authorised before exceeding the threshold.")
LEVEL_TEMPLATE = "{buyer} is at {total:.2f} t of {threshold:g} t ({share:.0%}) in {year}."
PLANNED_TEMPLATE = ("Planned shipments would take {buyer} to {total:.2f} t in {year}, above the {threshold:g} t "
                    "threshold; it must be an authorised declarant before they arrive.")


def level_for(total_t: float, threshold_t: Optional[float] = None) -> Optional[str]:
    threshold_t = settings.CBAM_DE_MINIMIS_T if threshold_t is None else threshold_t
    share = total_t / threshold_t if threshold_t > 0 else 0.0
    if share >= settings.THRESHOLD_CRITICAL:
        return "critical"
    if share >= settings.THRESHOLD_WARNING:
        return "warning"
    if share >= settings.THRESHOLD_INFO:
        return "info"
    return None


def exceeds(total_t: float, threshold_t: Optional[float] = None) -> bool:
    threshold_t = settings.CBAM_DE_MINIMIS_T if threshold_t is None else threshold_t
    return total_t > threshold_t + 1e-9


def counts_towards_threshold(cn_code: str) -> bool:
    """Electricity and hydrogen are left out of the 50 t count."""
    code = (cn_code or "").replace(" ", "")
    return not any(code.startswith(prefix) for prefix in settings.CBAM_DE_MINIMIS_EXCLUDED_CN)


def _counted(shipments: List[Shipment], year: int, status: Optional[str] = None) -> List[Shipment]:
    return [s for s in shipments if s.ship_date.year == year and counts_towards_threshold(s.cn_code)
            and (status is None or s.status == status)]


def customer_threshold(customer: EuCustomer, shipments: List[Shipment], year: int) -> CustomerThreshold:
    threshold = settings.CBAM_DE_MINIMIS_T
    shipped = sorted(_counted(shipments, year, "shipped"), key=lambda s: (s.ship_date, s.id or 0))
    planned = _counted(shipments, year, "planned")
    other = other_imports(customer).get(year, 0.0)
    shipped_t = sum(s.tonnes for s in shipped)
    planned_t = sum(s.tonnes for s in planned)
    total = shipped_t + other
    projected = total + planned_t

    crossing_date = None
    running = other  # timing of the buyer's other imports is unknown: counted from 1 January
    if exceeds(running):
        crossing_date = datetime.date(year, 1, 1)
    else:
        for s in shipped:
            running += s.tonnes
            if exceeds(running):
                crossing_date = s.ship_date
                break

    level = level_for(total)
    buyer = customer.name
    alerts: List[Alert] = []
    if level is not None:
        alerts.append(Alert(code="threshold_level", level=level, customer_id=customer.id, entity=f"customer:{customer.id}",
                            message=LEVEL_TEMPLATE.format(buyer=buyer, total=total, threshold=threshold,
                                                          share=total / threshold, year=year)))
    if exceeds(total):
        if not customer.authorised_declarant:
            alerts.append(Alert(code="not_authorised", level="critical", customer_id=customer.id,
                                entity=f"customer:{customer.id}",
                                message=NOT_AUTHORISED_TEMPLATE.format(buyer=buyer, threshold=threshold, year=year,
                                                                       total=total)))
        elif customer.authorised_date and crossing_date and customer.authorised_date > crossing_date:
            alerts.append(Alert(code="late_authorisation", level="critical", customer_id=customer.id,
                                entity=f"customer:{customer.id}",
                                message=LATE_AUTH_TEMPLATE.format(buyer=buyer, threshold=threshold,
                                                                  crossed=crossing_date,
                                                                  authorised=customer.authorised_date)))
    elif exceeds(projected) and not customer.authorised_declarant:
        alerts.append(Alert(code="planned_crossing", level="warning", customer_id=customer.id,
                            entity=f"customer:{customer.id}",
                            message=PLANNED_TEMPLATE.format(buyer=buyer, total=projected, year=year,
                                                            threshold=threshold)))

    return CustomerThreshold(
        customer_id=customer.id, customer_name=buyer, year=year,
        authorised_declarant=bool(customer.authorised_declarant), authorised_date=customer.authorised_date,
        shipped_t=shipped_t, planned_t=planned_t, other_known_t=other, buyer_total_known_t=total,
        projected_t=projected, threshold_t=threshold, share=total / threshold, level=level,
        exceeded=exceeds(total), crossing_date=crossing_date, alerts=alerts,
    )


def workspace_thresholds(db: Session, workspace_id: str, year: int) -> List[CustomerThreshold]:
    shipments = list_shipments(db, workspace_id, year=year)
    return [customer_threshold(c, [s for s in shipments if s.customer_id == c.id], year)
            for c in list_customers(db, workspace_id)]


def check_planned(customer: EuCustomer, shipments: List[Shipment], ship_date: datetime.date, tonnes: float,
                  cn_code: str = "7318 15 82") -> ShipmentCheckResult:
    """Would this shipment cross the 50 t threshold? Planned and shipped tonnes both count."""
    year = ship_date.year
    threshold = settings.CBAM_DE_MINIMIS_T
    current = customer_threshold(customer, shipments, year)
    before = current.projected_t
    added = tonnes if counts_towards_threshold(cn_code) else 0.0
    after = before + added
    crosses = (not exceeds(before)) and exceeds(after)
    alerts: List[Alert] = []
    message = None
    if crosses:
        message = CROSSING_TEMPLATE.format(buyer=customer.name, total=after, year=year)
        alerts.append(Alert(code="shipment_crosses", level="critical" if not customer.authorised_declarant else "warning",
                            customer_id=customer.id, message=message))
    elif exceeds(before) and not customer.authorised_declarant:
        message = NOT_AUTHORISED_TEMPLATE.format(buyer=customer.name, threshold=threshold, year=year, total=after)
        alerts.append(Alert(code="not_authorised", level="critical", customer_id=customer.id, message=message))
    elif level_for(after) is not None:
        message = LEVEL_TEMPLATE.format(buyer=customer.name, total=after, threshold=threshold,
                                        share=after / threshold, year=year)
        alerts.append(Alert(code="threshold_level", level=level_for(after), customer_id=customer.id, message=message))
    return ShipmentCheckResult(
        customer_id=customer.id, customer_name=customer.name, year=year, before_t=before, after_t=after,
        threshold_t=threshold, level_before=level_for(before), level_after=level_for(after), crosses_threshold=crosses,
        authorised_declarant=bool(customer.authorised_declarant), message=message, alerts=alerts,
    )


def check_planned_shipment(db: Session, workspace_id: str, customer_id: int, ship_date: datetime.date,
                           tonnes: float, cn_code: str = "7318 15 82") -> ShipmentCheckResult:
    customer = get_customer(db, customer_id)
    shipments = list_shipments(db, workspace_id, year=ship_date.year, customer_id=customer_id)
    return check_planned(customer, shipments, ship_date, tonnes, cn_code)
