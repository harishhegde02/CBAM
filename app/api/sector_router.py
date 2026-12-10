"""Sector assessments use product-attributed evidence or an electricity default factor."""
from datetime import date
from typing import Annotated, Literal, Union

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.db.models import SectorAssessment
from app.modules.calculation.sectors import calculate, catalog

router = APIRouter(tags=["Sector assessments"])
TextValue = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class EvidenceRecord(BaseModel, extra='forbid'):
    basis: Literal["reported", "estimated", "default"] | None = None
    evidence: TextValue


class Record(EvidenceRecord):
    value: float = Field(ge=0, allow_inf_nan=False)


class ActivityRecord(EvidenceRecord):
    quantity: float = Field(ge=0, allow_inf_nan=False)
    quantity_unit: TextValue
    factor_per_unit: float = Field(ge=0, allow_inf_nan=False)


class Assessment(BaseModel):
    installation: TextValue
    sector: str
    cn_code: str
    start: date
    end: date
    quantity: float = Field(gt=0, allow_inf_nan=False)
    records: dict[str, Union[Record, ActivityRecord]]


@router.get("/sectors")
def sector_catalog():
    return catalog()


@router.post("/sector-assessments", status_code=201)
def create_assessment(body: Assessment, db: Session = Depends(get_db)):
    if body.end < body.start:
        raise HTTPException(422, "Reporting period ends before it starts.")
    try:
        records = {}
        for key, record in body.records.items():
            if isinstance(record, ActivityRecord):
                if body.sector == "electricity":
                    raise ValueError("Supply the applicable published electricity factor in tCO2e/MWh.")
                value = record.quantity * record.factor_per_unit
            else:
                value = record.value
            records[key] = (value, record.evidence)
        result = calculate(body.sector, body.cn_code, body.quantity, records)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    report = {"inputs": body.model_dump(mode="json"), "result": result, "status": "Draft estimate"}
    row = SectorAssessment(report=report)
    db.add(row)
    db.commit()
    return {"id": row.id, **report}


@router.get("/sector-assessments/{assessment_id}")
def read_assessment(assessment_id: int, db: Session = Depends(get_db)):
    row = db.get(SectorAssessment, assessment_id)
    if row is None:
        raise HTTPException(404, "Assessment not found.")
    return {"id": row.id, **row.report}
