"""Deadline reminders and in-app notifications (Priority 3, feature 8).

Deadlines are computed on request (no background scheduler):
* authorisation needed - before a buyer exceeds the 50 t threshold
* annual declaration + certificate surrender for year N - 30 September N+1
* start of certificate sales on the common central platform - 1 February 2027
* publication of the quarterly certificate price (2026), about one week after
  the quarter ends (verify the exact date each quarter)

Open alerts and deadlines within DEADLINE_NOTIFY_DAYS are stored as
notifications once per dedupe key, so repeated calls add nothing new. E-mail is
optional (SMTP settings in env) and disabled by default.
"""

import datetime
import logging
import smtplib
from email.message import EmailMessage
from typing import List, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import ComplianceNotification
from app.modules.audit.log import write_audit
from app.modules.compliance.ledger import get_customer, list_shipments
from app.modules.compliance.thresholds import exceeds, workspace_thresholds
from app.modules.insights.cost import CERTIFICATE_PRICES
from app.schemas.compliance import Alert, Deadline

log = logging.getLogger(__name__)

AUTH_TEMPLATE = "{buyer} must be an authorised CBAM declarant before it exceeds {threshold:g} t in {year}."
AUTH_OVERDUE = "{buyer} exceeded {threshold:g} t on {date} without authorisation."
DECLARATION_TEMPLATE = "CBAM declaration and certificate surrender for {year} imports are due."
SALES_TEMPLATE = "Sale of CBAM certificates on the common central platform starts."
PRICE_TEMPLATE = "The {quarter} CBAM certificate price is expected to be published (approximate date - verify)."


def _level(days_left: Optional[int]) -> str:
    if days_left is None:
        return "warning"
    if days_left <= 30:
        return "critical"
    if days_left <= 90:
        return "warning"
    return "info"


def declaration_due(year: int) -> datetime.date:
    return datetime.date(year + 1, settings.DECLARATION_DUE_MONTH, settings.DECLARATION_DUE_DAY)


def price_publication_dates(year: int) -> List[tuple]:
    """(quarter, approximate publication date) for the quarters of ``year`` not yet published (2026 only)."""
    if year != 2026:
        return []
    published = {row["period"] for row in CERTIFICATE_PRICES}
    out = []
    for q in range(1, 5):
        label = f"Q{q} {year}"
        if label in published:
            continue
        next_start = datetime.date(year + (q == 4), 1 if q == 4 else 3 * q + 1, 1)
        out.append((label, next_start + datetime.timedelta(days=settings.PRICE_PUBLICATION_DAYS_AFTER_QUARTER)))
    return out


def compute_deadlines(db: Session, workspace_id: str, year: int,
                      today: Optional[datetime.date] = None) -> List[Deadline]:
    today = today or datetime.date.today()
    threshold = settings.CBAM_DE_MINIMIS_T
    items: List[Deadline] = []

    for row in workspace_thresholds(db, workspace_id, year):
        if row.authorised_declarant:
            continue
        if row.exceeded:
            date = row.crossing_date
            items.append(Deadline(kind="authorisation", title=f"Authorisation: {row.customer_name}", due_date=date,
                                  days_left=(date - today).days if date else None, level="critical",
                                  customer_id=row.customer_id,
                                  detail=AUTH_OVERDUE.format(buyer=row.customer_name, threshold=threshold, date=date)))
            continue
        if row.level is None and not exceeds(row.projected_t):
            continue
        # First planned shipment that would take the buyer above the threshold.
        due = None
        running = row.buyer_total_known_t
        customer = get_customer(db, row.customer_id)
        for s in sorted(list_shipments(db, workspace_id, year=year, customer_id=customer.id),
                        key=lambda s: (s.ship_date, s.id)):
            if s.status != "planned":
                continue
            running += s.tonnes
            if exceeds(running):
                due = s.ship_date
                break
        detail = AUTH_TEMPLATE.format(buyer=row.customer_name, threshold=threshold, year=year)
        if due is None:
            detail += " No planned shipment crosses it yet; check before the next one."
        days = (due - today).days if due else None
        items.append(Deadline(kind="authorisation", title=f"Authorisation: {row.customer_name}", due_date=due,
                              days_left=days, level=_level(days) if due else "warning",
                              customer_id=row.customer_id, detail=detail))

    due = declaration_due(year)
    days = (due - today).days
    items.append(Deadline(kind="declaration", title=f"Declaration + surrender ({year})", due_date=due,
                          days_left=days, level=_level(days), detail=DECLARATION_TEMPLATE.format(year=year)))

    sales = datetime.date.fromisoformat(settings.CERTIFICATE_SALES_START)
    if sales >= today - datetime.timedelta(days=30):
        days = (sales - today).days
        items.append(Deadline(kind="certificate_sales", title="Certificate sales start", due_date=sales,
                              days_left=days, level="info" if days > 30 else "warning", detail=SALES_TEMPLATE))

    for quarter, date in price_publication_dates(year):
        days = (date - today).days
        items.append(Deadline(kind="price_publication", title=f"{quarter} price publication", due_date=date,
                              days_left=days, level="info", verify=True, detail=PRICE_TEMPLATE.format(quarter=quarter)))
    return sorted(items, key=lambda d: (d.due_date or datetime.date.max, d.kind))


# ---------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------


def send_email(subject: str, body: str) -> bool:
    """Sends one e-mail when SMTP is enabled and configured. Never raises."""
    if not (settings.SMTP_ENABLED and settings.SMTP_HOST and settings.NOTIFY_EMAIL_TO):
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = settings.SMTP_FROM or settings.SMTP_USER
    msg["To"] = settings.NOTIFY_EMAIL_TO
    msg.set_content(body)
    try:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as smtp:
            smtp.starttls()
            if settings.SMTP_USER:
                smtp.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            smtp.send_message(msg)
        return True
    except (OSError, smtplib.SMTPException) as exc:  # pragma: no cover - network
        log.warning("Notification e-mail not sent: %s", exc)
        return False


def _store(db: Session, workspace_id: str, key: str, kind: str, level: str, message: str,
           due_date: Optional[datetime.date] = None) -> Optional[ComplianceNotification]:
    if db.query(ComplianceNotification).filter_by(dedupe_key=key).first() is not None:
        return None
    row = ComplianceNotification(workspace_id=workspace_id, dedupe_key=key, kind=kind, level=level,
                                 message=message, due_date=due_date)
    db.add(row)
    db.flush()
    row.emailed = send_email(f"CBAM compliance {level}: {kind}", message)
    write_audit(db, workspace_id=workspace_id, entity_type="notification", entity_id=row.id, action="created",
                new_value={"kind": kind, "level": level, "message": message, "emailed": row.emailed})
    return row


def sync_notifications(db: Session, workspace_id: str, year: int, alerts: List[Alert], deadlines: List[Deadline],
                       today: Optional[datetime.date] = None) -> List[ComplianceNotification]:
    """Stores new notifications for open alerts and near deadlines. Idempotent."""
    today = today or datetime.date.today()
    new = []
    for a in alerts:
        key = f"{workspace_id}|alert|{a.code}|{a.entity or a.customer_id or ''}|{year}"
        row = _store(db, workspace_id, key, "alert", a.level, a.message)
        if row is not None:
            new.append(row)
    for d in deadlines:
        if d.days_left is None and d.kind != "authorisation":
            continue
        if d.days_left is not None and d.days_left > settings.DEADLINE_NOTIFY_DAYS:
            continue
        key = f"{workspace_id}|deadline|{d.kind}|{d.customer_id or ''}|{d.due_date}"
        row = _store(db, workspace_id, key, "deadline", d.level, f"{d.title}: {d.detail}", d.due_date)
        if row is not None:
            new.append(row)
    return new


def list_notifications(db: Session, workspace_id: str, unread_only: bool = False) -> List[ComplianceNotification]:
    query = db.query(ComplianceNotification).filter_by(workspace_id=workspace_id)
    if unread_only:
        query = query.filter(ComplianceNotification.read_at.is_(None))
    return query.order_by(ComplianceNotification.id.desc()).all()


def mark_read(db: Session, notification_id: int, actor: str = "user") -> ComplianceNotification:
    row = db.get(ComplianceNotification, notification_id)
    if row is None:
        raise LookupError(f"Notification {notification_id} not found.")
    if row.read_at is None:
        row.read_at = datetime.datetime.now(datetime.timezone.utc)
        write_audit(db, workspace_id=row.workspace_id, entity_type="notification", entity_id=row.id,
                    action="read", actor=actor, old_value="unread", new_value="read")
        db.flush()
    return row
