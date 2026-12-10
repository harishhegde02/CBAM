"""CBAM certificate liability per shipment (Priority 3, feature 3). ESTIMATE.

Per shipment, through the Priority 2 cost estimator (no formula is repeated here):
    certificates = tonnes x max(0, SEE - benchmark x CBAM factor x CSCF)
    cost         = certificates x certificate price - carbon price paid x tonnes
SEE and its P5/P95 are read from the passport version the shipment is pinned
to (stored result + seeded Monte Carlo), so the liability does not move when
the workspace inputs change later.

Price: 2026 imports use the quarterly price of the quarter of import. If that
quarter is not published yet, the latest known price is used and the line is
flagged "price not yet published".
"""

import datetime
import json
from collections import OrderedDict
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import ComplianceSettings, EuCustomer, PassportVersion, Shipment
from app.modules.compliance.ledger import list_shipments
from app.modules.insights.analysis import Band
from app.modules.insights.cost import CBAM_FACTOR, CERTIFICATE_PRICES, DISCLAIMER, CostInputs, estimate_cost
from app.schemas.compliance import LiabilitySummary, LiabilityTotal, ShipmentLiability

NO_SEE_WARNING = "No SEE: the pinned passport version has no calculation - liability unknown."
PRICE_WARNING = "Price for {quarter} not yet published; the latest known price ({period}) is used."
STATUS_NOTE = "Passport v{number} is {status}: the SEE is not reviewed yet."
TRANSITIONAL_NOTE = "Imports before {year} are in the transitional period: no certificates are owed."


def quarter_of(day: datetime.date) -> str:
    return f"Q{(day.month - 1) // 3 + 1} {day.year}"


def price_for(day: datetime.date) -> Tuple[float, str, bool]:
    """Returns (EUR/tCO2e, price period, published?) for an import date."""
    wanted = quarter_of(day)
    for row in CERTIFICATE_PRICES:
        if row["period"] == wanted:
            return row["eur_per_tco2"], row["period"], True
    latest = CERTIFICATE_PRICES[-1]
    return latest["eur_per_tco2"], latest["period"], False


def get_settings(db: Session, workspace_id: str, year: int) -> Optional[ComplianceSettings]:
    return db.query(ComplianceSettings).filter_by(workspace_id=workspace_id, year=year).first()


def cost_parameters(row: Optional[ComplianceSettings]) -> Dict[str, float]:
    return {
        "benchmark_tco2_per_t": (row.benchmark_tco2_per_t if row and row.benchmark_tco2_per_t is not None else 0.0),
        "cscf": (row.cscf if row and row.cscf else 1.0),
        "carbon_price_paid_eur_per_t": (row.carbon_price_paid_eur_per_t
                                        if row and row.carbon_price_paid_eur_per_t is not None else 0.0),
    }


def version_see(version: Optional[PassportVersion]) -> Optional[Tuple[float, Band]]:
    """SEE and P5/P50/P95 stored on a passport version, or None when it has no result."""
    if version is None or not version.result_json:
        return None
    stored = json.loads(version.result_json)
    see = stored["result"]["see_tco2_per_t"]
    unc = stored.get("uncertainty") or {}
    band = Band(p5=unc.get("p5", see), p50=unc.get("p50", see), p95=unc.get("p95", see))
    return see, band


def shipment_liability(shipment: Shipment, version: Optional[PassportVersion], params: Dict[str, float]) -> ShipmentLiability:
    year = shipment.ship_date.year
    line = ShipmentLiability(
        shipment_id=shipment.id, invoice_ref=shipment.invoice_ref, customer_id=shipment.customer_id,
        ship_date=shipment.ship_date, quarter=quarter_of(shipment.ship_date), tonnes=shipment.tonnes,
        status=shipment.status, liability_known=False,
        passport_version=version.version_number if version else None,
        passport_status=version.status if version else None,
    )
    if year < settings.CBAM_DEFINITIVE_START_YEAR:
        line.liability_known = True
        line.certificates = line.certificates_p5 = line.certificates_p95 = 0.0
        line.cost_eur = line.cost_p5_eur = line.cost_p95_eur = 0.0
        line.warnings.append(TRANSITIONAL_NOTE.format(year=settings.CBAM_DEFINITIVE_START_YEAR))
        return line
    see_band = version_see(version)
    if see_band is None:
        line.warnings.append(NO_SEE_WARNING)
        return line
    see, band = see_band
    if version.status == "Draft":
        line.warnings.append(STATUS_NOTE.format(number=version.version_number, status=version.status))
    price, period, published = price_for(shipment.ship_date)
    if not published:
        line.warnings.append(PRICE_WARNING.format(quarter=line.quarter, period=period))
    factor_year = min(max(year, min(CBAM_FACTOR)), max(CBAM_FACTOR))
    estimate = estimate_cost(see, band, CostInputs(
        shipment_tonnes=shipment.tonnes, certificate_price_eur=price, year=factor_year, **params))
    line.see_tco2_per_t = see
    line.liability_known = True
    line.certificates = estimate.central.certificates
    line.certificates_p5 = estimate.low.certificates
    line.certificates_p95 = estimate.high.certificates
    line.price_eur, line.price_period, line.price_published = price, period, published
    line.cost_eur = estimate.central.cost_eur
    line.cost_p5_eur = estimate.low.cost_eur
    line.cost_p95_eur = estimate.high.cost_eur
    return line


def _total(key: str, lines: List[ShipmentLiability]) -> LiabilityTotal:
    known = [x for x in lines if x.liability_known]
    return LiabilityTotal(
        key=key, tonnes=sum(x.tonnes for x in lines),
        certificates=sum(x.certificates or 0.0 for x in known),
        certificates_p5=sum(x.certificates_p5 or 0.0 for x in known),
        certificates_p95=sum(x.certificates_p95 or 0.0 for x in known),
        cost_eur=sum(x.cost_eur or 0.0 for x in known),
        cost_p5_eur=sum(x.cost_p5_eur or 0.0 for x in known),
        cost_p95_eur=sum(x.cost_p95_eur or 0.0 for x in known),
        shipments_without_liability=len(lines) - len(known),
    )


def liability_summary(db: Session, workspace_id: str, year: int) -> LiabilitySummary:
    params = cost_parameters(get_settings(db, workspace_id, year))
    shipments = list_shipments(db, workspace_id, year=year)
    versions: Dict[int, PassportVersion] = {}
    lines = []
    for s in shipments:
        if s.passport_version_id is not None and s.passport_version_id not in versions:
            versions[s.passport_version_id] = db.get(PassportVersion, s.passport_version_id)
        lines.append(shipment_liability(s, versions.get(s.passport_version_id), params))

    names = {c.id: c.name for c in db.query(EuCustomer).filter_by(workspace_id=workspace_id)}
    by_customer: "OrderedDict[int, List[ShipmentLiability]]" = OrderedDict()
    for line in lines:
        by_customer.setdefault(line.customer_id, []).append(line)
    quarters = [f"Q{q} {year}" for q in range(1, 5)]
    return LiabilitySummary(
        year=year,
        shipments=lines,
        by_customer=[_total(names.get(cid, str(cid)), rows) for cid, rows in by_customer.items()],
        by_quarter=[_total(q, [x for x in lines if x.quarter == q]) for q in quarters],
        year_total=_total(str(year), lines),
        parameters={**params, "cbam_factor": CBAM_FACTOR.get(year, 0.0)},
        formula=("certificates = tonnes x max(0, SEE - benchmark x CBAM factor x CSCF); "
                 "cost = certificates x quarterly price - carbon price paid x tonnes"),
        disclaimer=DISCLAIMER,
    )
