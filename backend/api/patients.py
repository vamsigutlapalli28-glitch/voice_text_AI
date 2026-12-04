"""Patient profile search and registration endpoints for doctor consultation workflows."""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from database.db import get_db
from database.models import User
from schemas.consultations import (
    PatientCreateRequest,
    PatientListResponse,
    PatientResponse,
    PatientUpdateRequest,
)
from security.auth_security import require_doctor_user
from services.patient_service import create_patient, get_patient_or_404, search_patients, update_patient

router = APIRouter(prefix="/api/patients", tags=["Patients"])


@router.get("", response_model=PatientListResponse, summary="Search or list registered patients")
def list_or_search_patients(
    search: str = Query(default="", max_length=120),
    limit: int = Query(default=30, ge=1, le=100),
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> PatientListResponse:
    """Search registered patients by full name, phone, patient code, or email."""
    _ = current_user
    rows = search_patients(db, query=search, limit=limit)
    items = [PatientResponse.model_validate(row) for row in rows]
    return PatientListResponse(total=len(items), items=items)


@router.post(
    "",
    response_model=PatientResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new patient",
)
def register_patient(
    payload: PatientCreateRequest,
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> PatientResponse:
    """Create a patient profile and assign an immutable patient code."""
    patient = create_patient(db, payload, current_user)
    return PatientResponse.model_validate(patient)


@router.get("/{patient_id}", response_model=PatientResponse, summary="Get patient profile details")
def get_patient_detail(
    patient_id: int,
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> PatientResponse:
    """Retrieve a single registered patient profile."""
    _ = current_user
    return PatientResponse.model_validate(get_patient_or_404(db, patient_id))


@router.patch("/{patient_id}", response_model=PatientResponse, summary="Update patient profile details")
def patch_patient_detail(
    patient_id: int,
    payload: PatientUpdateRequest,
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> PatientResponse:
    """Update patient demographics or portal contact fields."""
    patient = update_patient(db, patient_id=patient_id, payload=payload, actor_user=current_user)
    return PatientResponse.model_validate(patient)
