"""Helpers shared by the Priority 3 compliance tests."""

import calendar
import datetime

from tests.helpers import make_doc

BENCH_SEE = 2.28507552


def calculated_workspace(db, ws, window=True):
    """Benchmark workspace with a calculated passport (v1). Optionally sets a 2026 reporting window."""
    from app.modules.calculation.workspace_calc import run_workspace_calculation

    if window:
        ws.reporting_start = datetime.date(2026, 1, 1)
        ws.reporting_end = datetime.date(2026, 12, 31)
    run_workspace_calculation(db, ws.id)
    db.commit()
    return ws


def month_bill(db, workspace_id, year, month, stream="electricity", value=None, start=None, end=None):
    """One bill covering a calendar month (or the given period). Value in kWh or L."""
    start = start or datetime.date(year, month, 1)
    end = end or datetime.date(year, month, calendar.monthrange(year, month)[1])
    if stream == "electricity":
        fields = [("electricity_consumed", value, "kWh", "scope2_electricity")]
        utility = "electricity"
    else:
        fields = [("furnace_oil_quantity", value, "L", "scope1_fuel")]
        utility = "fuel"
    return make_doc(db, workspace_id, f"{stream}_{year}_{month:02d}_{start.day}.pdf", fields,
                    utility_type=utility, period_start=start, period_end=end)


def customer(db, workspace_id, name="Buyer GmbH", authorised=False, authorised_date=None):
    from app.modules.compliance.ledger import create_customer

    row = create_customer(db, workspace_id, name, "DE", None, authorised, authorised_date)
    db.commit()
    return row


def ship(db, workspace_id, customer_id, tonnes, day, ref, status="shipped", cn_code="7318 15 82"):
    from app.modules.compliance.ledger import create_shipment

    row = create_shipment(db, workspace_id, customer_id, day, tonnes, ref, cn_code=cn_code, status=status)
    db.commit()
    return row
