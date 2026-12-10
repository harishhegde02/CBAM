"""Pydantic v2 schemas for the Priority 3 CBAM compliance monitor.

Every number in these models is produced by deterministic code (the Priority 1
engine, the Priority 2 cost estimator or the modules in app/modules/compliance).
Cost and penalty figures carry ``label = "ESTIMATE"``.
"""

import datetime
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

Level = Literal["info", "warning", "critical"]
ShipmentStatus = Literal["planned", "shipped"]


# ---------------------------------------------------------------------
# Customers and shipments
# ---------------------------------------------------------------------


class CustomerCreate(BaseModel):
    workspace_id: str
    name: str = Field(..., min_length=1)
    country: Optional[str] = None
    eori: Optional[str] = None
    authorised_declarant: bool = False
    authorised_date: Optional[datetime.date] = None
    actor: str = "user"


class CustomerUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1)
    country: Optional[str] = None
    eori: Optional[str] = None
    authorised_declarant: Optional[bool] = None
    authorised_date: Optional[datetime.date] = None
    actor: str = "user"


class OtherImportsUpdate(BaseModel):
    year: int = Field(..., ge=2023, le=2100)
    other_known_cbam_imports_t: float = Field(..., ge=0, description="Buyer's other known CBAM imports (t), excl. electricity/hydrogen")
    actor: str = "user"


class CustomerRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    workspace_id: str
    name: str
    country: Optional[str] = None
    eori: Optional[str] = None
    authorised_declarant: bool
    authorised_date: Optional[datetime.date] = None
    other_known_imports: Dict[int, float] = Field(default_factory=dict)


class ShipmentCreate(BaseModel):
    workspace_id: str
    customer_id: int
    cn_code: str = "7318 15 82"
    ship_date: datetime.date
    tonnes: float = Field(..., description="Tonnes of product; must be > 0")
    invoice_ref: str = Field(..., min_length=1)
    status: ShipmentStatus = "planned"
    actor: str = "user"


class ShipmentUpdate(BaseModel):
    cn_code: Optional[str] = None
    ship_date: Optional[datetime.date] = None
    tonnes: Optional[float] = None
    invoice_ref: Optional[str] = Field(None, min_length=1)
    status: Optional[ShipmentStatus] = None
    actor: str = "user"


class ShipmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    workspace_id: str
    customer_id: int
    cn_code: str
    ship_date: datetime.date
    tonnes: float
    invoice_ref: str
    status: str
    passport_version_id: Optional[int] = None
    input_hash: Optional[str] = None


class ShipmentCheckRequest(BaseModel):
    workspace_id: str
    customer_id: int
    ship_date: datetime.date
    tonnes: float = Field(..., gt=0)
    cn_code: str = "7318 15 82"


# ---------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------


class Alert(BaseModel):
    code: str
    level: Level
    message: str
    customer_id: Optional[int] = None
    entity: Optional[str] = None


class CustomerThreshold(BaseModel):
    customer_id: int
    customer_name: str
    year: int
    authorised_declarant: bool
    authorised_date: Optional[datetime.date] = None
    shipped_t: float
    planned_t: float
    other_known_t: float
    buyer_total_known_t: float = Field(..., description="Your shipped tonnes + the buyer's other known imports")
    projected_t: float = Field(..., description="buyer_total_known_t + your planned shipments")
    threshold_t: float
    share: float
    level: Optional[Level] = None
    exceeded: bool
    crossing_date: Optional[datetime.date] = None
    alerts: List[Alert] = Field(default_factory=list)


class ShipmentCheckResult(BaseModel):
    customer_id: int
    customer_name: str
    year: int
    before_t: float
    after_t: float
    threshold_t: float
    level_before: Optional[Level] = None
    level_after: Optional[Level] = None
    crosses_threshold: bool
    authorised_declarant: bool
    message: Optional[str] = None
    alerts: List[Alert] = Field(default_factory=list)


# ---------------------------------------------------------------------
# Liability
# ---------------------------------------------------------------------


class ShipmentLiability(BaseModel):
    shipment_id: int
    invoice_ref: str
    customer_id: int
    ship_date: datetime.date
    quarter: str
    tonnes: float
    status: str
    passport_version: Optional[int] = None
    passport_status: Optional[str] = None
    see_tco2_per_t: Optional[float] = None
    liability_known: bool
    certificates: Optional[float] = None
    certificates_p5: Optional[float] = None
    certificates_p95: Optional[float] = None
    price_eur: Optional[float] = None
    price_period: Optional[str] = None
    price_published: bool = True
    cost_eur: Optional[float] = None
    cost_p5_eur: Optional[float] = None
    cost_p95_eur: Optional[float] = None
    warnings: List[str] = Field(default_factory=list)


class LiabilityTotal(BaseModel):
    key: str
    tonnes: float
    certificates: float
    certificates_p5: float
    certificates_p95: float
    cost_eur: float
    cost_p5_eur: float
    cost_p95_eur: float
    shipments_without_liability: int = 0


class LiabilitySummary(BaseModel):
    label: str = "ESTIMATE"
    year: int
    shipments: List[ShipmentLiability]
    by_customer: List[LiabilityTotal]
    by_quarter: List[LiabilityTotal]
    year_total: LiabilityTotal
    parameters: Dict[str, float]
    formula: str
    disclaimer: str


# ---------------------------------------------------------------------
# Penalty
# ---------------------------------------------------------------------


class PenaltyRequest(BaseModel):
    certificates_due: Optional[float] = Field(None, ge=0, description="tCO2e of certificates due; omit to use the year's liability")
    workspace_id: Optional[str] = None
    year: Optional[int] = None
    pct_not_surrendered: float = Field(..., ge=0, le=100)
    authorised: bool = True
    certificate_price_eur: Optional[float] = Field(None, gt=0)
    inflation_index: Optional[float] = Field(None, gt=0)


class PenaltyEstimate(BaseModel):
    label: str = "ESTIMATE"
    authorised: bool
    certificates_due: float
    pct_not_surrendered: float
    tco2_not_covered: float = Field(..., description="Penalty base: tCO2e not covered (authorised) or all embedded tCO2e (unauthorised)")
    rate_eur_per_t_min: float
    rate_eur_per_t_max: float
    inflation_index: float
    penalty_min_eur: float
    penalty_max_eur: float
    exempt_from_surrender: bool = Field(False, description="Unauthorised import: paying the penalty exempts the importer from declaration and surrender")
    certificates_still_owed: Optional[float] = Field(None, description="Authorised case only; None when exempt")
    certificate_price_eur: float
    still_owed_cost_eur: Optional[float] = Field(None, description="Authorised case only; None when exempt")
    total_min_eur: float
    total_max_eur: float
    notes: List[str]
    disclaimer: str


# ---------------------------------------------------------------------
# Targets, monthly production, budget, forecast
# ---------------------------------------------------------------------


class SettingsUpdate(BaseModel):
    workspace_id: str
    year: int = Field(..., ge=2023, le=2100)
    target_see: Optional[float] = Field(None, gt=0)
    annual_budget_tco2: Optional[float] = Field(None, gt=0)
    benchmark_tco2_per_t: float = Field(0.0, ge=0)
    cscf: float = Field(1.0, gt=0, le=1)
    carbon_price_paid_eur_per_t: float = Field(0.0, ge=0)
    actor: str = "user"


class MonthlyProductionEntry(BaseModel):
    workspace_id: str
    year: int = Field(..., ge=2023, le=2100)
    month: int = Field(..., ge=1, le=12)
    product_t: float = Field(..., gt=0)
    wire_rod_t: Optional[float] = Field(None, ge=0)
    installation_t: Optional[float] = Field(None, gt=0)
    actor: str = "user"


class MonthRow(BaseModel):
    month: int
    label: str
    status: Literal["complete", "incomplete", "no_data"]
    missing_streams: List[str] = Field(default_factory=list)
    production_source: Literal["monthly_entry", "pro_rated", "none"] = "none"
    see_basis: Optional[str] = None
    tco2: Optional[float] = None
    energy_tco2: Optional[float] = None
    precursor_tco2: Optional[float] = None
    production_t: Optional[float] = None
    see_tco2_per_t: Optional[float] = None
    cumulative_tco2: Optional[float] = None
    above_target: Optional[bool] = None


class BudgetStatus(BaseModel):
    year: int
    target_see: Optional[float] = None
    annual_budget_tco2: Optional[float] = None
    months: List[MonthRow]
    complete_months: int
    cumulative_tco2: float
    latest_month: Optional[int] = None
    latest_see: Optional[float] = None
    projected_annual_tco2: Optional[float] = None
    alerts: List[Alert] = Field(default_factory=list)
    notes: List[str] = Field(default_factory=list)


class ForecastSeries(BaseModel):
    quantity: str
    unit: str
    method: Literal["run_rate", "linear", "none"]
    months_used: int
    actual_to_date: float
    run_rate: Optional[float] = None
    linear: Optional[float] = None
    central: Optional[float] = None
    low: Optional[float] = None
    high: Optional[float] = None
    band_basis: str
    pro_rated_months: List[int] = Field(default_factory=list)
    monthly_actual: List[Optional[float]] = Field(default_factory=list)
    monthly_projected: List[Optional[float]] = Field(default_factory=list)


class Forecast(BaseModel):
    label: str = "ESTIMATE"
    year: int
    as_of: datetime.date
    tco2: ForecastSeries
    shipped_t: ForecastSeries
    cbam_cost_eur: ForecastSeries
    notes: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------
# Anomalies, deadlines, notifications
# ---------------------------------------------------------------------


class AnomalyRead(BaseModel):
    id: int
    stream: str
    document_id: Optional[int] = None
    filename: Optional[str] = None
    period_start: Optional[datetime.date] = None
    period_end: Optional[datetime.date] = None
    metric: str
    value: float
    median: float
    z_score: Optional[float] = None
    pct_change: Optional[float] = None
    reasons: List[str]
    status: str
    dismiss_reason: Optional[str] = None
    dismissed_by: Optional[str] = None


class StreamHistory(BaseModel):
    stream: str
    periods: int
    status: Literal["ok", "not_enough_history"]
    message: Optional[str] = None


class AnomalyReport(BaseModel):
    streams: List[StreamHistory]
    anomalies: List[AnomalyRead]
    thresholds: Dict[str, float]


class DismissRequest(BaseModel):
    reason: str = Field(..., min_length=3)
    actor: str = Field(..., min_length=1)


class Deadline(BaseModel):
    kind: str
    title: str
    due_date: Optional[datetime.date] = None
    days_left: Optional[int] = None
    level: Level
    detail: str
    customer_id: Optional[int] = None
    verify: bool = False


class NotificationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    level: str
    message: str
    due_date: Optional[datetime.date] = None
    emailed: bool
    read_at: Optional[datetime.datetime] = None
    created_at: datetime.datetime
