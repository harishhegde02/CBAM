"""SEE target and carbon budget from billing-period data (Priority 3, feature 5).

Bills (DocumentRecord with a billing period and extracted quantities) are split
across calendar months by days. For each month:

* every energy stream the passport uses (electricity, each fuel) must be fully
  covered by bills, otherwise the month is "incomplete" and lists the missing
  streams. Nothing is pro-rated silently: incomplete months get no tCO2 here.
* the month's quantities are put into a copy of the workspace's resolved engine
  inputs and run through ``compute_emissions`` (no formula is repeated).
* production: with a monthly production entry (product t, wire-rod t) the SEE is
  an engine result. Without one, product and precursor tonnes are pro-rated from
  the reporting period by days and the SEE is labelled
  "estimated - no monthly production data".

Only the forecast fills missing streams by pro-rating, and labels those months.
"""

import datetime
import calendar
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import ComplianceSettings, MonthlyProduction
from app.modules.audit.log import write_audit
from app.modules.calculation.engine import EngineInputError, IncompleteInputError, compute_emissions
from app.modules.calculation.unit_converter import CANONICAL_UNITS, FUEL_FORMS, UnitError
from app.modules.gaps.fallbacks import build_engine_inputs
from app.modules.gaps.register import get_workspace
from app.modules.validation.rules import check_unit, effective_value_unit, infer_field_type, workspace_documents
from app.schemas.compliance import Alert, BudgetStatus, MonthRow
from app.schemas.workspace import EngineInputs

ESTIMATED_SEE = "estimated - no monthly production data"
ENGINE_SEE = "engine - monthly production data"
TARGET_TEMPLATE = "SEE in {label} was {see:.3f} tCO2/t, above the target of {target:.3f} tCO2/t."
BUDGET_TEMPLATE = ("Projected {year} emissions of {projected:,.1f} tCO2 exceed the annual budget of "
                   "{budget:,.1f} tCO2.")


@dataclass
class BillPeriod:
    document_id: int
    filename: str
    stream: str  # "electricity" or "fuel:<key>"
    start: datetime.date
    end: datetime.date  # inclusive
    quantity: float
    unit: str

    @property
    def days(self) -> int:
        return (self.end - self.start).days + 1


@dataclass
class MonthData:
    month: int
    days: int
    quantities: Dict[str, float] = field(default_factory=dict)
    covered_days: Dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------
# Bills
# ---------------------------------------------------------------------


def _fuel_key(text: str, default: Optional[str]) -> Optional[str]:
    low = (text or "").lower().replace(" ", "_")
    for slug in FUEL_FORMS:
        if slug in low:
            return slug
    return default


def bill_periods(db: Session, workspace_id: str, default_fuel: Optional[str] = None) -> List[BillPeriod]:
    """Energy bills with a billing period, quantity in the canonical unit. Data is only read."""
    periods = []
    for doc in workspace_documents(db, workspace_id):
        if doc.period_start is None or doc.period_end is None or doc.period_end < doc.period_start:
            continue
        utility = (doc.utility_type or "").strip().lower()
        if utility in {"production", "precursor"}:
            continue
        totals: Dict[str, Tuple[float, str]] = {}
        for f in doc.extracted_fields:
            value, unit = effective_value_unit(f)
            if value is None:
                continue
            key = _fuel_key(f.field_name, None) or _fuel_key(doc.filename, default_fuel)
            ftype = infer_field_type(f.field_name, f.field_category, unit, key)
            if ftype == "electricity" and utility in {"", "electricity"}:
                stream = "electricity"
            elif ftype in {"liquid_fuel", "gas"} or (ftype == "mass" and (f.field_category or "") == "scope1_fuel"):
                if utility not in {"", "fuel"}:
                    continue
                stream = f"fuel:{key or 'fuel'}"
            else:
                continue
            try:
                converted, canonical = check_unit(value, unit, ftype)
            except UnitError:
                continue
            prev = totals.get(stream, (0.0, canonical))[0]
            totals[stream] = (prev + converted, canonical)
        for stream, (qty, unit) in totals.items():
            periods.append(BillPeriod(document_id=doc.id, filename=doc.filename, stream=stream,
                                      start=doc.period_start, end=doc.period_end, quantity=qty, unit=unit))
    return sorted(periods, key=lambda p: (p.stream, p.start, p.document_id))


def month_bounds(year: int, month: int) -> Tuple[datetime.date, datetime.date]:
    return datetime.date(year, month, 1), datetime.date(year, month, calendar.monthrange(year, month)[1])


def overlap_days(a_start: datetime.date, a_end: datetime.date, b_start: datetime.date, b_end: datetime.date) -> int:
    start, end = max(a_start, b_start), min(a_end, b_end)
    return max(0, (end - start).days + 1)


def split_by_month(bills: List[BillPeriod], year: int) -> Dict[int, MonthData]:
    """Splits each bill across the calendar months of ``year`` in proportion to days."""
    months = {m: MonthData(month=m, days=calendar.monthrange(year, m)[1]) for m in range(1, 13)}
    for bill in bills:
        for m in range(1, 13):
            m_start, m_end = month_bounds(year, m)
            days = overlap_days(bill.start, bill.end, m_start, m_end)
            if days == 0:
                continue
            data = months[m]
            data.quantities[bill.stream] = data.quantities.get(bill.stream, 0.0) + bill.quantity * days / bill.days
            data.covered_days[bill.stream] = data.covered_days.get(bill.stream, 0) + days
    return months


# ---------------------------------------------------------------------
# Monthly engine runs
# ---------------------------------------------------------------------


def expected_streams(inputs: EngineInputs) -> List[str]:
    streams = []
    if inputs.electricity is not None and inputs.electricity.value > 0:
        streams.append("electricity")
    streams += [f"fuel:{f.key}" for f in inputs.fuels if f.quantity.value > 0]
    return streams


def window_days(ws) -> Tuple[int, Optional[str]]:
    if ws.reporting_start and ws.reporting_end and ws.reporting_end >= ws.reporting_start:
        return (ws.reporting_end - ws.reporting_start).days + 1, None
    return 365, "No reporting window set: a 365-day reporting period is assumed for pro-rating."


def _with(ev, value: float, unit: Optional[str] = None):
    return ev.model_copy(update={"value": value, "unit": unit or ev.unit})


def month_inputs(base: EngineInputs, quantities: Dict[str, float], production: Optional[MonthlyProduction],
                 share: float) -> Tuple[EngineInputs, str]:
    """Copy of ``base`` holding one month. ``share`` = month days / reporting-period days."""
    inputs = base.model_copy(deep=True)
    if inputs.electricity is not None and "electricity" in quantities:
        inputs.electricity = _with(inputs.electricity, quantities["electricity"], CANONICAL_UNITS["electricity"])
    for fuel in inputs.fuels:
        stream = f"fuel:{fuel.key}"
        if stream in quantities:
            form = FUEL_FORMS.get(fuel.key) or "liquid_fuel"
            fuel.quantity = _with(fuel.quantity, quantities[stream], CANONICAL_UNITS[form])

    if production is not None:
        alpha = 1.0
        if base.total_installation_production is not None and base.total_installation_production.value > 0:
            alpha = base.target_production.value / base.total_installation_production.value
        target_annual = base.target_production.value
        inputs.target_production = _with(base.target_production, production.product_t)
        if inputs.total_installation_production is not None:
            total = production.installation_t if production.installation_t else production.product_t / alpha
            inputs.total_installation_production = _with(base.total_installation_production, total)
        ratio = production.product_t / target_annual if target_annual > 0 else 0.0
        wire_index = next((i for i, p in enumerate(inputs.precursors) if p.key == "wire_rod"), 0)
        for i, prec in enumerate(inputs.precursors):
            if i == wire_index and production.wire_rod_t is not None:
                prec.quantity = _with(prec.quantity, production.wire_rod_t, "t")
            else:
                prec.quantity = _with(prec.quantity, prec.quantity.value * ratio)
        return inputs, "monthly_entry"

    inputs.target_production = _with(base.target_production, base.target_production.value * share)
    if inputs.total_installation_production is not None:
        inputs.total_installation_production = _with(base.total_installation_production,
                                                     base.total_installation_production.value * share)
    for prec in inputs.precursors:
        prec.quantity = _with(prec.quantity, prec.quantity.value * share)
    return inputs, "pro_rated"


def base_stream_quantity(base: EngineInputs, stream: str, share: float) -> float:
    """The passport's quantity for one stream, pro-rated to a month (forecast only)."""
    from app.modules.calculation.unit_converter import canonical_factor

    if stream == "electricity" and base.electricity is not None:
        return base.electricity.value * canonical_factor(base.electricity.unit, "electricity") * share
    for fuel in base.fuels:
        if stream == f"fuel:{fuel.key}":
            form = FUEL_FORMS.get(fuel.key) or "liquid_fuel"
            return fuel.quantity.value * canonical_factor(fuel.quantity.unit, form) * share
    return 0.0


def production_entries(db: Session, workspace_id: str, year: int) -> Dict[int, MonthlyProduction]:
    rows = db.query(MonthlyProduction).filter_by(workspace_id=workspace_id, year=year).all()
    return {r.month: r for r in rows}


def last_bill_month(bills: List[BillPeriod], year: int) -> int:
    ends = [min(b.end, datetime.date(year, 12, 31)) for b in bills if b.start.year <= year <= b.end.year]
    return max((e.month for e in ends), default=0)


def monthly_rows(db: Session, workspace_id: str, year: int, prorate_missing: bool = False,
                 target_see: Optional[float] = None) -> Tuple[List[MonthRow], List[str], Optional[EngineInputs]]:
    """One row per month from January to the last month with bill data."""
    ws = get_workspace(db, workspace_id)
    notes: List[str] = []
    try:
        base = build_engine_inputs(db, workspace_id)
    except (IncompleteInputError, EngineInputError):
        base = None
        notes.append("The passport calculation is incomplete: monthly tCO2 and SEE cannot be computed.")
    default_fuel = base.fuels[0].key if base is not None and base.fuels else None
    bills = bill_periods(db, workspace_id, default_fuel)
    months = split_by_month(bills, year)
    last = last_bill_month(bills, year)
    expected = expected_streams(base) if base is not None else sorted({b.stream for b in bills})
    production = production_entries(db, workspace_id, year)
    days_total, note = window_days(ws)
    if note:
        notes.append(note)

    rows: List[MonthRow] = []
    cumulative = 0.0
    for m in range(1, last + 1):
        data = months[m]
        label = datetime.date(year, m, 1).strftime("%b %Y")
        missing = []
        for stream in expected:
            covered = min(data.covered_days.get(stream, 0), data.days)
            if covered == 0:
                missing.append(f"{stream} (no bill)")
            elif covered < data.days:
                missing.append(f"{stream} ({covered}/{data.days} days)")
        row = MonthRow(month=m, label=label, status="incomplete" if missing else "complete", missing_streams=missing)
        if base is None or (missing and not prorate_missing):
            rows.append(row)
            continue
        share = data.days / days_total
        quantities = dict(data.quantities)
        if missing:  # forecast only: fill the uncovered days from the passport, pro-rated
            for stream in expected:
                covered = min(data.covered_days.get(stream, 0), data.days)
                if covered < data.days:
                    gap_share = (data.days - covered) / days_total
                    quantities[stream] = quantities.get(stream, 0.0) + base_stream_quantity(base, stream, gap_share)
        inputs, source = month_inputs(base, quantities, production.get(m), share)
        try:
            result = compute_emissions(inputs)
        except EngineInputError as exc:
            notes.append(f"{label}: {exc}")
            rows.append(row)
            continue
        cumulative += result.total_tco2
        row.production_source = source
        row.see_basis = ENGINE_SEE if source == "monthly_entry" else ESTIMATED_SEE
        row.tco2 = result.total_tco2
        row.precursor_tco2 = result.precursor_tco2
        row.energy_tco2 = result.total_tco2 - result.precursor_tco2
        row.production_t = result.target_production_t
        row.see_tco2_per_t = result.see_tco2_per_t
        row.cumulative_tco2 = cumulative
        if target_see is not None:
            row.above_target = result.see_tco2_per_t > target_see
        rows.append(row)
    return rows, notes, base


# ---------------------------------------------------------------------
# Settings, production entries and the budget status
# ---------------------------------------------------------------------


def get_settings(db: Session, workspace_id: str, year: int) -> Optional[ComplianceSettings]:
    return db.query(ComplianceSettings).filter_by(workspace_id=workspace_id, year=year).first()


def _settings_dict(row: ComplianceSettings) -> Dict:
    return {"target_see": row.target_see, "annual_budget_tco2": row.annual_budget_tco2,
            "benchmark_tco2_per_t": row.benchmark_tco2_per_t, "cscf": row.cscf,
            "carbon_price_paid_eur_per_t": row.carbon_price_paid_eur_per_t}


def save_settings(db: Session, workspace_id: str, year: int, actor: str = "user", **values) -> ComplianceSettings:
    get_workspace(db, workspace_id)
    row = get_settings(db, workspace_id, year)
    old = None if row is None else _settings_dict(row)
    if row is None:
        row = ComplianceSettings(workspace_id=workspace_id, year=year)
        db.add(row)
    for key, value in values.items():
        setattr(row, key, value)
    db.flush()
    write_audit(db, workspace_id=workspace_id, entity_type="compliance_settings", entity_id=row.id,
                action="created" if old is None else "updated", actor=actor, old_value=old,
                new_value={"year": year, **_settings_dict(row)})
    return row


def save_production(db: Session, workspace_id: str, year: int, month: int, product_t: float,
                    wire_rod_t: Optional[float] = None, installation_t: Optional[float] = None,
                    actor: str = "user") -> MonthlyProduction:
    get_workspace(db, workspace_id)
    if product_t <= 0:
        raise ValueError("Monthly product tonnes must be greater than 0.")
    row = db.query(MonthlyProduction).filter_by(workspace_id=workspace_id, year=year, month=month).first()
    old = None if row is None else {"product_t": row.product_t, "wire_rod_t": row.wire_rod_t,
                                    "installation_t": row.installation_t}
    if row is None:
        row = MonthlyProduction(workspace_id=workspace_id, year=year, month=month, product_t=product_t)
        db.add(row)
    row.product_t, row.wire_rod_t, row.installation_t = product_t, wire_rod_t, installation_t
    db.flush()
    write_audit(db, workspace_id=workspace_id, entity_type="monthly_production", entity_id=row.id,
                action="created" if old is None else "updated", actor=actor, old_value=old,
                new_value={"year": year, "month": month, "product_t": product_t, "wire_rod_t": wire_rod_t,
                           "installation_t": installation_t})
    return row


def delete_production(db: Session, workspace_id: str, year: int, month: int, actor: str = "user") -> None:
    row = db.query(MonthlyProduction).filter_by(workspace_id=workspace_id, year=year, month=month).first()
    if row is None:
        raise LookupError(f"No production entry for {year}-{month:02d}.")
    write_audit(db, workspace_id=workspace_id, entity_type="monthly_production", entity_id=row.id,
                action="deleted", actor=actor,
                old_value={"year": year, "month": month, "product_t": row.product_t, "wire_rod_t": row.wire_rod_t})
    db.delete(row)
    db.flush()


def budget_status(db: Session, workspace_id: str, year: int,
                  projected_annual_tco2: Optional[float] = None) -> BudgetStatus:
    cfg = get_settings(db, workspace_id, year)
    target = cfg.target_see if cfg else None
    budget = cfg.annual_budget_tco2 if cfg else None
    rows, notes, _ = monthly_rows(db, workspace_id, year, target_see=target)
    complete = [r for r in rows if r.tco2 is not None]
    latest = complete[-1] if complete else None
    alerts: List[Alert] = []
    if target is not None and latest is not None and latest.see_tco2_per_t > target:
        message = TARGET_TEMPLATE.format(label=latest.label, see=latest.see_tco2_per_t, target=target)
        if latest.see_basis == ESTIMATED_SEE:
            message += " (SEE estimated - no monthly production data.)"
        alerts.append(Alert(code="see_above_target", level="warning", entity=f"month:{year}-{latest.month:02d}",
                            message=message))
    if budget is not None and projected_annual_tco2 is not None and projected_annual_tco2 > budget:
        alerts.append(Alert(code="budget_exceeded", level="warning", entity=f"budget:{year}",
                            message=BUDGET_TEMPLATE.format(year=year, projected=projected_annual_tco2, budget=budget)))
    incomplete = [r.label for r in rows if r.status == "incomplete"]
    if incomplete:
        notes.append("Incomplete months (missing bills, no tCO2 shown): " + ", ".join(incomplete) + ".")
    return BudgetStatus(
        year=year, target_see=target, annual_budget_tco2=budget, months=rows, complete_months=len(complete),
        cumulative_tco2=sum(r.tco2 for r in complete), latest_month=latest.month if latest else None,
        latest_see=latest.see_tco2_per_t if latest else None, projected_annual_tco2=projected_annual_tco2,
        alerts=alerts, notes=notes,
    )
