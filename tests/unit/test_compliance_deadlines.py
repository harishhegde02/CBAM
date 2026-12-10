"""Deadline reminders and idempotent notifications."""

import datetime

from app.config import settings
from app.db.models import AuditLog, ComplianceNotification
from app.modules.compliance import deadlines as dl
from app.schemas.compliance import Alert
from tests.compliance_helpers import customer, ship

D = datetime.date
TODAY = D(2026, 11, 29)


def test_fixed_deadlines():
    assert dl.declaration_due(2026) == D(2027, 9, 30)
    assert dl.declaration_due(2027) == D(2028, 9, 30)
    assert dl.price_publication_dates(2026) == [("Q4 2026", D(2027, 1, 8))]
    assert dl.price_publication_dates(2027) == []


def test_computed_deadlines(db, workspace):
    c = customer(db, workspace.id, "Near GmbH")
    ship(db, workspace.id, c.id, 46.0, D(2026, 3, 1), "N1")
    ship(db, workspace.id, c.id, 6.0, D(2026, 12, 10), "N2", status="planned")
    items = {d.kind: d for d in dl.compute_deadlines(db, workspace.id, 2026, TODAY)}
    auth = items["authorisation"]
    assert auth.due_date == D(2026, 12, 10) and auth.days_left == 11 and auth.level == "critical"
    assert items["declaration"].due_date == D(2027, 9, 30) and items["declaration"].days_left == 305
    assert items["certificate_sales"].due_date == D(2027, 2, 1)
    assert items["price_publication"].verify


def test_authorisation_overdue_when_already_crossed(db, workspace):
    c = customer(db, workspace.id, "Over")
    ship(db, workspace.id, c.id, 52.0, D(2026, 8, 15), "O1")
    auth = next(d for d in dl.compute_deadlines(db, workspace.id, 2026, TODAY) if d.kind == "authorisation")
    assert auth.days_left < 0 and auth.level == "critical"


def test_authorised_buyer_has_no_authorisation_deadline(db, workspace):
    c = customer(db, workspace.id, "OK", authorised=True, authorised_date=D(2026, 1, 1))
    ship(db, workspace.id, c.id, 60.0, D(2026, 3, 1), "K1")
    assert all(d.kind != "authorisation" for d in dl.compute_deadlines(db, workspace.id, 2026, TODAY))


def test_notifications_are_idempotent_and_can_be_read(db, workspace):
    alerts = [Alert(code="not_authorised", level="critical", message="X", customer_id=1, entity="customer:1")]
    deadlines = dl.compute_deadlines(db, workspace.id, 2026, TODAY)
    first = dl.sync_notifications(db, workspace.id, 2026, alerts, deadlines, TODAY)
    assert {n.kind for n in first} == {"alert", "deadline"}
    assert all(not n.emailed for n in first)  # SMTP disabled by default
    assert dl.sync_notifications(db, workspace.id, 2026, alerts, deadlines, TODAY) == []
    # declaration is 305 days away: outside the notification window
    assert not any("Declaration" in n.message for n in dl.list_notifications(db, workspace.id))
    row = dl.mark_read(db, first[0].id)
    assert row.read_at is not None
    assert len(dl.list_notifications(db, workspace.id, unread_only=True)) == len(first) - 1
    assert db.query(AuditLog).filter_by(entity_type="notification", action="read").count() == 1


def test_email_disabled_by_default():
    assert settings.SMTP_ENABLED is False
    assert dl.send_email("s", "b") is False


def test_email_sent_when_enabled(monkeypatch, db, workspace):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            sent.append((host, port))

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self):
            pass

        def login(self, user, pw):
            pass

        def send_message(self, msg):
            sent.append(msg["Subject"])

    monkeypatch.setattr(settings, "SMTP_ENABLED", True)
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.test")
    monkeypatch.setattr(settings, "NOTIFY_EMAIL_TO", "ops@example.test")
    monkeypatch.setattr(dl.smtplib, "SMTP", FakeSMTP)
    rows = dl.sync_notifications(db, workspace.id, 2026,
                                 [Alert(code="x", level="warning", message="m", entity="e")], [], TODAY)
    assert rows[0].emailed and sent[0] == ("smtp.test", settings.SMTP_PORT)
    assert db.query(ComplianceNotification).count() == 1
