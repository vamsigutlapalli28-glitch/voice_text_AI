"""Patient profile management service supporting search, registration, and user linking."""

from typing import List, Optional
import uuid

from fastapi import HTTPException, status
from sqlalchemy import or_
from sqlalchemy.orm import Session

from database.models import ConsultationAuditLog, Patient, User
from schemas.consultations import PatientCreateRequest, PatientUpdateRequest


def _generate_patient_code(db: Session) -> str:
    for _ in range(10):
        candidate = f"PT-{uuid.uuid4().hex[:6].upper()}"
        if not db.query(Patient).filter(Patient.patient_code == candidate).first():
            return candidate
    return f"PT-{uuid.uuid4().hex[:8].upper()}"


def _resolve_linked_user_id(db: Session, email: Optional[str], phone: Optional[str]) -> Optional[int]:
    if email:
        match = db.query(User).filter(User.email == email.strip().lower()).first()
        if match:
            return match.id
    if phone:
        clean_phone = phone.strip()
        if clean_phone:
            match = db.query(User).filter(User.phone == clean_phone).first()
            if match:
                return match.id
    return None


def create_patient(db: Session, payload: PatientCreateRequest, actor_user: User) -> Patient:
    """Register a new patient record with unique code and optional linked portal user."""
    normalized_email = payload.email.strip().lower() if payload.email else None
    normalized_phone = payload.phone.strip() if payload.phone else None

    if normalized_phone:
        existing_phone = (
            db.query(Patient)
            .filter(Patient.phone == normalized_phone, Patient.full_name.ilike(payload.full_name.strip()))
            .first()
        )
        if existing_phone:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A patient with this name and phone number is already registered.",
            )

    linked_user_id = _resolve_linked_user_id(db, normalized_email, normalized_phone)
    patient = Patient(
        created_by_user_id=actor_user.id,
        linked_user_id=linked_user_id,
        full_name=payload.full_name.strip(),
        patient_code=_generate_patient_code(db),
        phone=normalized_phone,
        email=normalized_email,
        date_of_birth=payload.date_of_birth.strip() if payload.date_of_birth else None,
        gender=payload.gender.strip() if payload.gender else None,
        preferred_language=(payload.preferred_language or "auto").strip().lower(),
        notes=payload.notes.strip() if payload.notes else None,
    )
    db.add(patient)
    db.flush()
    db.add(
        ConsultationAuditLog(
            actor_user_id=actor_user.id,
            action="patient_registered",
            details_json={"patient_id": patient.id, "patient_code": patient.patient_code},
        )
    )
    db.commit()
    db.refresh(patient)
    return patient


def search_patients(
    db: Session,
    *,
    query: str = "",
    limit: int = 30,
) -> List[Patient]:
    """Search patients by full name, phone, patient_code, or email."""
    q = db.query(Patient)
    cleaned = (query or "").strip()
    if cleaned:
        like_term = f"%{cleaned}%"
        q = q.filter(
            or_(
                Patient.full_name.ilike(like_term),
                Patient.phone.ilike(like_term),
                Patient.patient_code.ilike(like_term),
                Patient.email.ilike(like_term),
            )
        )
    return q.order_by(Patient.updated_at.desc(), Patient.id.desc()).limit(max(1, min(limit, 100))).all()


def get_patient_or_404(db: Session, patient_id: int) -> Patient:
    patient = db.query(Patient).filter(Patient.id == patient_id).first()
    if not patient:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient record not found.")
    return patient


def update_patient(
    db: Session,
    *,
    patient_id: int,
    payload: PatientUpdateRequest,
    actor_user: User,
) -> Patient:
    patient = get_patient_or_404(db, patient_id)
    if payload.full_name is not None:
        patient.full_name = payload.full_name.strip()
    if payload.phone is not None:
        patient.phone = payload.phone.strip() or None
    if payload.email is not None:
        patient.email = payload.email.strip().lower() if payload.email else None
    if payload.date_of_birth is not None:
        patient.date_of_birth = payload.date_of_birth.strip() or None
    if payload.gender is not None:
        patient.gender = payload.gender.strip() or None
    if payload.preferred_language is not None:
        patient.preferred_language = payload.preferred_language.strip().lower()
    if payload.notes is not None:
        patient.notes = payload.notes.strip() or None

    if patient.linked_user_id is None:
        patient.linked_user_id = _resolve_linked_user_id(db, patient.email, patient.phone)

    db.add(
        ConsultationAuditLog(
            actor_user_id=actor_user.id,
            action="patient_updated",
            details_json={"patient_id": patient.id},
        )
    )
    db.commit()
    db.refresh(patient)
    return patient
