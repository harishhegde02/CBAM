"""Passport versions and review events for immutable sector assessment snapshots."""
import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import SectorAssessment, SectorReviewEvent
from app.modules.review.status import (
    DRAFT, EXPERT_REVIEWED, EXTERNALLY_VERIFIED, REQUIRED_EXTRA, STATUS_WORDING,
    TRANSITIONS, USER_CONFIRMED,
)

router = APIRouter(prefix="/sector-assessments", tags=["Sector passports"])


def get_row(db, assessment_id):
    row = db.get(SectorAssessment, assessment_id)
    if row is None:
        raise HTTPException(404, "Assessment not found.")
    return row


def series_ids(db, inputs):
    query = db.query(SectorAssessment.id)
    for field in ("installation", "sector", "cn_code", "start", "end"):
        query = query.filter(SectorAssessment.report["inputs"][field].as_string() == inputs[field])
    return [r.id for r in query.order_by(SectorAssessment.id)]


class ReviewRequest(BaseModel):
    to: str
    actor: str = Field(min_length=1, max_length=100)
    role: str
    note: str = ""
    extra_fields: dict = Field(default_factory=dict)


@router.get("")
def list_assessments(installation: str, db: Session = Depends(get_db)):
    rows = db.query(SectorAssessment).filter(
        SectorAssessment.report["inputs"]["installation"].as_string() == installation
    ).order_by(SectorAssessment.id.desc())
    return [{"id": row.id, **{k: row.report["inputs"][k] for k in ("sector", "cn_code", "start", "end")}}
            for row in rows]


@router.get("/{assessment_id}/passport")
def passport(assessment_id: int, db: Session = Depends(get_db)):
    row = get_row(db, assessment_id)
    inputs = row.report["inputs"]
    ids = series_ids(db, inputs)
    number = ids.index(row.id) + 1
    events = db.query(SectorReviewEvent).filter_by(assessment_id=row.id).order_by(SectorReviewEvent.id).all()
    history = []
    status = DRAFT
    for event in events:
        history.append({"id": event.id, "version_number": number, "from": status, "to": event.to_status,
                        "actor": event.actor, "role": event.role, "note": event.note,
                        "extra": event.details, "timestamp": event.timestamp})
        status = event.to_status
    roles = {to: role for (frm, to), role in TRANSITIONS.items() if frm == status}
    return {"version_number": number, "status": status, "status_wording": STATUS_WORDING[status],
            "input_hash": hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest(),
            "history": history, "versions": ids, "required_role": roles, "allowed_next": list(roles),
            "verifier_details": events[-1].details if status == EXTERNALLY_VERIFIED else None}


@router.post("/{assessment_id}/passport/transition")
def review(assessment_id: int, body: ReviewRequest, db: Session = Depends(get_db)):
    state = passport(assessment_id, db)
    if state["required_role"].get(body.to) != body.role or not body.actor.strip():
        raise HTTPException(409, "Select the next review step, enter your name and choose its required role.")
    details = body.extra_fields
    if body.to == USER_CONFIRMED and details.get("declaration") is not True:
        raise HTTPException(409, "Confirm the completeness of this assessment and its evidence.")
    if body.to == EXPERT_REVIEWED and not body.note.strip():
        raise HTTPException(409, "Enter a reviewer note.")
    for field in REQUIRED_EXTRA.get(body.to, []):
        if not isinstance(details.get(field), str) or not details[field].strip():
            raise HTTPException(409, f"Enter {field.replace('_', ' ')}.")
    db.add(SectorReviewEvent(assessment_id=assessment_id, to_status=body.to, actor=body.actor.strip(),
                             role=body.role, note=body.note.strip(), details=details))
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "This review step has already been recorded.") from exc
    return passport(assessment_id, db)
