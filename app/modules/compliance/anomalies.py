"""Anomaly detection on energy bills (Priority 3, feature 7).

For each energy stream (electricity, each fuel) every bill period is normalised
per day and, when monthly production entries cover the period, per tonne of
product. A period is flagged when

* its robust z-score  0.6745 x (x - median) / MAD  exceeds ANOMALY_Z_THRESHOLD, or
* its change against the previous period exceeds +/- ANOMALY_PCT_CHANGE.
  The comparison is skipped when the previous period is itself a z-score
  outlier, so the period after a spike is not flagged just for returning to normal.

A stream needs at least ANOMALY_MIN_PERIODS periods, otherwise "not enough
history". Flags are stored so they can be dismissed with a reason and a name
(audit-logged), like validation waivers. The bill data is never altered.
"""

import datetime
import json
import statistics
from typing import Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import AnomalyFlag, MonthlyProduction
from app.modules.audit.log import write_audit
from app.modules.compliance.budget import BillPeriod, bill_periods, month_bounds, overlap_days
from app.modules.gaps.register import get_workspace, load_inputs
from app.schemas.compliance import AnomalyRead, AnomalyReport, StreamHistory

NOT_ENOUGH = "Not enough history: {n} period(s), at least {min} needed."
Z_REASON = "{metric}: {value:.4g} vs median {median:.4g} (robust z = {z:+.2f}, |z| > {limit:g})"
PCT_REASON = "{metric}: {pct:+.0%} vs previous period (limit +/- {limit:.0%})"


class AnomalyError(ValueError):
    pass


def robust_z(values: List[float]) -> Tuple[float, float, List[Optional[float]]]:
    """Returns (median, MAD, z-scores). z is None when MAD is 0."""
    med = statistics.median(values)
    mad = statistics.median([abs(v - med) for v in values])
    if mad == 0:
        return med, mad, [None for _ in values]
    return med, mad, [0.6745 * (v - med) / mad for v in values]


def detect(values: List[Optional[float]], metric: str) -> List[Dict]:
    """Pure detector. Returns one dict per value: flagged, reasons, median, z, pct."""
    out = [{"flagged": False, "reasons": [], "median": None, "z": None, "pct": None, "value": v} for v in values]
    present = [(i, v) for i, v in enumerate(values) if v is not None]
    if len(present) < settings.ANOMALY_MIN_PERIODS:
        return out
    med, _, zs = robust_z([v for _, v in present])
    z_flag = {}
    for (i, v), z in zip(present, zs):
        out[i]["median"], out[i]["z"] = med, z
        z_flag[i] = z is not None and abs(z) > settings.ANOMALY_Z_THRESHOLD
        if z_flag[i]:
            out[i]["flagged"] = True
            out[i]["reasons"].append(Z_REASON.format(metric=metric, value=v, median=med, z=z,
                                                     limit=settings.ANOMALY_Z_THRESHOLD))
    for (prev_i, prev), (i, v) in zip(present, present[1:]):
        if prev == 0:
            continue
        pct = (v - prev) / prev
        out[i]["pct"] = pct
        if z_flag.get(prev_i):
            continue
        if abs(pct) > settings.ANOMALY_PCT_CHANGE:
            out[i]["flagged"] = True
            out[i]["reasons"].append(PCT_REASON.format(metric=metric, pct=pct, limit=settings.ANOMALY_PCT_CHANGE))
    return out


def period_production(entries: Dict[Tuple[int, int], MonthlyProduction], start: datetime.date,
                      end: datetime.date) -> Optional[float]:
    """Product tonnes in a period from monthly entries; None unless every month touched has one."""
    total = 0.0
    day = datetime.date(start.year, start.month, 1)
    while day <= end:
        m_start, m_end = month_bounds(day.year, day.month)
        entry = entries.get((day.year, day.month))
        if entry is None:
            return None
        total += entry.product_t * overlap_days(start, end, m_start, m_end) / ((m_end - m_start).days + 1)
        day = m_end + datetime.timedelta(days=1)
    return total


def _fingerprint(workspace_id: str, bill: BillPeriod) -> str:
    return f"{workspace_id}|{bill.stream}|{bill.document_id}"


def _read(flag: AnomalyFlag) -> AnomalyRead:
    d = json.loads(flag.details_json or "{}")
    return AnomalyRead(id=flag.id, stream=flag.stream, document_id=flag.document_id, filename=d.get("filename"),
                       period_start=flag.period_start, period_end=flag.period_end, metric=d.get("metric", ""),
                       value=d.get("value", 0.0), median=d.get("median", 0.0), z_score=d.get("z"),
                       pct_change=d.get("pct"), reasons=d.get("reasons", []), status=flag.status,
                       dismiss_reason=flag.dismiss_reason, dismissed_by=flag.dismissed_by)


def scan(db: Session, workspace_id: str, include_dismissed: bool = True) -> AnomalyReport:
    """Runs the detector and stores new flags (idempotent). Returns current anomalies."""
    ws = get_workspace(db, workspace_id)
    fuels = load_inputs(ws).fuels
    bills = bill_periods(db, workspace_id, fuels[0].fuel_key if fuels else None)
    entries = {(r.year, r.month): r for r in db.query(MonthlyProduction).filter_by(workspace_id=workspace_id)}
    by_stream: Dict[str, List[BillPeriod]] = {}
    for bill in bills:
        by_stream.setdefault(bill.stream, []).append(bill)

    streams: List[StreamHistory] = []
    anomalies: List[AnomalyRead] = []
    for stream, periods in sorted(by_stream.items()):
        periods.sort(key=lambda p: p.start)
        if len(periods) < settings.ANOMALY_MIN_PERIODS:
            streams.append(StreamHistory(stream=stream, periods=len(periods), status="not_enough_history",
                                         message=NOT_ENOUGH.format(n=len(periods), min=settings.ANOMALY_MIN_PERIODS)))
            continue
        streams.append(StreamHistory(stream=stream, periods=len(periods), status="ok"))
        unit = periods[0].unit
        per_day = detect([p.quantity / p.days for p in periods], f"{unit}/day")
        tonnes = [period_production(entries, p.start, p.end) for p in periods]
        per_t = detect([p.quantity / t if t else None for p, t in zip(periods, tonnes)], f"{unit}/t product")
        for bill, a, b in zip(periods, per_day, per_t):
            if not (a["flagged"] or b["flagged"]):
                continue
            main = a if a["flagged"] else b
            details = {"filename": bill.filename, "metric": f"{unit}/day" if main is a else f"{unit}/t product",
                       "value": main["value"], "median": main["median"], "z": main["z"], "pct": main["pct"],
                       "reasons": a["reasons"] + b["reasons"], "quantity": bill.quantity, "days": bill.days}
            fp = _fingerprint(workspace_id, bill)
            flag = db.query(AnomalyFlag).filter_by(fingerprint=fp).first()
            if flag is None:
                flag = AnomalyFlag(workspace_id=workspace_id, fingerprint=fp, stream=stream,
                                   document_id=bill.document_id, period_start=bill.start, period_end=bill.end,
                                   details_json=json.dumps(details))
                db.add(flag)
                db.flush()
                write_audit(db, workspace_id=workspace_id, entity_type="anomaly", entity_id=flag.id,
                            action="flagged", new_value=details)
            else:
                flag.details_json = json.dumps(details)
            if include_dismissed or flag.status == "open":
                anomalies.append(_read(flag))
    db.flush()
    return AnomalyReport(streams=streams, anomalies=anomalies, thresholds={
        "z_score": settings.ANOMALY_Z_THRESHOLD, "pct_change": settings.ANOMALY_PCT_CHANGE,
        "min_periods": settings.ANOMALY_MIN_PERIODS})


def dismiss(db: Session, flag_id: int, reason: str, actor: str) -> AnomalyRead:
    flag = db.get(AnomalyFlag, flag_id)
    if flag is None:
        raise LookupError(f"Anomaly {flag_id} not found.")
    if not (reason or "").strip() or not (actor or "").strip():
        raise AnomalyError("A reason and the name of the person dismissing are required.")
    if flag.status == "dismissed":
        raise AnomalyError("This anomaly is already dismissed.")
    flag.status = "dismissed"
    flag.dismiss_reason = reason.strip()
    flag.dismissed_by = actor.strip()
    flag.dismissed_at = datetime.datetime.now(datetime.timezone.utc)
    write_audit(db, workspace_id=flag.workspace_id, entity_type="anomaly", entity_id=flag.id, action="dismissed",
                actor=actor, old_value="open", new_value="dismissed", reason=reason)
    db.flush()
    return _read(flag)
