"""Year-end forecast (Priority 3, feature 6). ESTIMATE.

Methods, applied to the monthly series from January to the last month with data:
* run-rate (always):  year = actual to date / months x 12
* linear trend (>= FORECAST_LINEAR_MIN_MONTHS months): least-squares line through
  the months; the remaining months are read off the line (never below 0).
  When available the linear figure is the central forecast.

Band: "SEE uncertainty only" = central scaled by P5/SEE and P95/SEE from the
seeded Monte Carlo (``simulate_engine``, seed 42). With a linear trend the fit's
residual spread is added: +/- 1.645 x s x sqrt(remaining months).

For the tCO2 forecast, months with missing bills are filled by pro-rating the
passport's quantities (those months are listed in ``pro_rated_months``).
"""

import datetime
import math
from typing import List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.modules.compliance.budget import monthly_rows
from app.modules.compliance.ledger import list_shipments
from app.modules.compliance.liability import cost_parameters, get_settings, liability_summary
from app.modules.calculation.engine import compute_emissions
from app.modules.insights.analysis import Band
from app.modules.insights.cost import CBAM_FACTOR, DEFAULT_PRICE, CostInputs, estimate_cost
from app.modules.uncertainty.monte_carlo import simulate_engine
from app.schemas.compliance import Forecast, ForecastSeries

Z90 = 1.645  # two-sided 90 % (P5-P95) for the residual spread


def linear_fit(values: List[float]) -> Tuple[float, float, float]:
    """Least squares y = a + b x for x = 1..n. Returns (a, b, residual standard deviation)."""
    n = len(values)
    xs = list(range(1, n + 1))
    mx = sum(xs) / n
    my = sum(values) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    b = sum((x - mx) * (y - my) for x, y in zip(xs, values)) / sxx if sxx else 0.0
    a = my - b * mx
    ssr = sum((y - (a + b * x)) ** 2 for x, y in zip(xs, values))
    s = math.sqrt(ssr / (n - 2)) if n > 2 else 0.0
    return a, b, s


def project(values: List[float], quantity: str, unit: str, see_ratio: Optional[Tuple[float, float]] = None,
            months_in_year: int = 12) -> ForecastSeries:
    """Projects a monthly series (months 1..n) to the full year."""
    n = len(values)
    actual = sum(values)
    if n == 0:
        return ForecastSeries(quantity=quantity, unit=unit, method="none", months_used=0, actual_to_date=0.0,
                              band_basis="no data yet")
    run_rate = actual / n * months_in_year
    remaining = months_in_year - n
    linear = None
    resid = 0.0
    projected: List[Optional[float]] = [None] * n
    if n >= settings.FORECAST_LINEAR_MIN_MONTHS:
        a, b, resid = linear_fit(values)
        future = [max(0.0, a + b * x) for x in range(n + 1, months_in_year + 1)]
        linear = actual + sum(future)
        projected += future
        method, central = "linear", linear
    else:
        mean = actual / n
        projected += [mean] * remaining
        method, central = "run_rate", run_rate

    low = high = central
    basis = []
    if see_ratio is not None:
        low, high = central * see_ratio[0], central * see_ratio[1]
        basis.append("SEE uncertainty only (Monte Carlo P5-P95, seed %d)" % settings.MC_DEFAULT_SEED)
    if method == "linear" and remaining > 0:
        spread = Z90 * resid * math.sqrt(remaining)
        low, high = max(0.0, low - spread), high + spread
        basis.append(f"plus linear-fit residual spread (+/- {Z90} x s x sqrt({remaining} months))")
    if not basis:
        basis.append("no band (run-rate with no SEE uncertainty)")
    return ForecastSeries(quantity=quantity, unit=unit, method=method, months_used=n, actual_to_date=actual,
                          run_rate=run_rate, linear=linear, central=central, low=low, high=high,
                          band_basis="; ".join(basis), monthly_actual=list(values) + [None] * remaining,
                          monthly_projected=projected)


def elapsed_months(year: int, as_of: datetime.date) -> int:
    if as_of.year < year:
        return 0
    if as_of.year > year:
        return 12
    return as_of.month


def year_forecast(db: Session, workspace_id: str, year: int, as_of: Optional[datetime.date] = None) -> Forecast:
    as_of = as_of or datetime.date.today()
    notes: List[str] = []
    rows, row_notes, base = monthly_rows(db, workspace_id, year, prorate_missing=True)
    notes += row_notes

    see_ratio = None
    cost_band = None
    if base is not None:
        see = compute_emissions(base).see_tco2_per_t
        mc = simulate_engine(base)
        if see > 0:
            see_ratio = (mc.p5 / see, mc.p95 / see)
        cost_band = (see, Band(p5=mc.p5, p50=mc.p50, p95=mc.p95))

    values = []
    for r in rows:
        if r.tco2 is None:
            break
        values.append(r.tco2)
    tco2 = project(values, "tCO2", "tCO2", see_ratio)
    tco2.pro_rated_months = [r.month for r in rows[:len(values)] if r.status == "incomplete"]
    if tco2.pro_rated_months:
        notes.append("tCO2 forecast: months with missing bills were pro-rated from the passport: "
                     + ", ".join(str(m) for m in tco2.pro_rated_months) + ".")

    months = elapsed_months(year, as_of)
    shipped = [s for s in list_shipments(db, workspace_id, year=year) if s.status == "shipped"]
    monthly_t = [sum(s.tonnes for s in shipped if s.ship_date.month == m) for m in range(1, months + 1)]
    tonnes = project(monthly_t, "shipped tonnes", "t")
    notes.append("Shipped-tonnes forecast uses shipments marked 'shipped'; planned shipments are not added.")

    cost = ForecastSeries(quantity="CBAM cost", unit="EUR", method="none", months_used=0, actual_to_date=0.0,
                          band_basis="needs a complete passport calculation")
    if cost_band is not None and tonnes.method != "none":
        params = cost_parameters(get_settings(db, workspace_id, year))
        factor_year = min(max(year, min(CBAM_FACTOR)), max(CBAM_FACTOR))
        per_t = estimate_cost(cost_band[0], cost_band[1], CostInputs(
            shipment_tonnes=1.0, certificate_price_eur=DEFAULT_PRICE["eur_per_tco2"], year=factor_year, **params))
        liability = liability_summary(db, workspace_id, year)
        to_date = sum(x.cost_eur or 0.0 for x in liability.shipments
                      if x.status == "shipped" and x.liability_known and x.ship_date.month <= months)
        to_date_p5 = sum(x.cost_p5_eur or 0.0 for x in liability.shipments
                         if x.status == "shipped" and x.liability_known and x.ship_date.month <= months)
        to_date_p95 = sum(x.cost_p95_eur or 0.0 for x in liability.shipments
                          if x.status == "shipped" and x.liability_known and x.ship_date.month <= months)
        rest = max(0.0, tonnes.central - tonnes.actual_to_date)
        rest_low = max(0.0, tonnes.low - tonnes.actual_to_date)
        rest_high = max(0.0, tonnes.high - tonnes.actual_to_date)
        cost = ForecastSeries(
            quantity="CBAM cost", unit="EUR", method=tonnes.method, months_used=tonnes.months_used,
            actual_to_date=to_date, run_rate=None, linear=None,
            central=to_date + rest * per_t.central.cost_per_t_eur,
            low=to_date_p5 + rest_low * per_t.low.cost_per_t_eur,
            high=to_date_p95 + rest_high * per_t.high.cost_per_t_eur,
            band_basis=("shipped-tonnes forecast x current passport cost/t at the latest published price "
                        f"({DEFAULT_PRICE['period']}); band = SEE uncertainty only"
                        + (" plus the tonnes linear-fit residual spread" if tonnes.method == "linear" else "")),
        )
        notes.append(f"Future quarters use the latest published certificate price ({DEFAULT_PRICE['period']}).")
    return Forecast(year=year, as_of=as_of, tco2=tco2, shipped_t=tonnes, cbam_cost_eur=cost, notes=notes)
