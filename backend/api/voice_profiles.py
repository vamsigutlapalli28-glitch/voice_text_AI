"""Doctor voice profile enrollment, status, consent management, and revocation routes."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from config import Settings, get_settings
from database.db import get_db
from database.models import ConsultationAuditLog, DoctorVoiceProfile, User
from schemas.common import ApiMessageResponse
from schemas.consultations import EnrolledDoctorListResponse, VoiceProfileStatusResponse
from security.auth_security import require_doctor_user
from services.consultation_service import list_enrolled_doctors
from services.voice_embedding_service import (
    AudioQualityError,
    SpeechBrainEcapaExtractor,
    VoiceEmbeddingExtractor,
    VoiceModelUnavailableError,
    decode_audio_bytes_to_pcm,
    encrypt_embedding,
    get_voice_embedding_extractor,
    validate_enrollment_audio,
    validate_voice_encryption_key_configured,
)

router = APIRouter(prefix="/api/voice-profile", tags=["Voice Profiles"])

VoiceExtractorFactory = Callable[[Settings], VoiceEmbeddingExtractor]


def get_voice_extractor_factory() -> VoiceExtractorFactory:
    """FastAPI dependency returning SpeechBrain ECAPA-TDNN extractor factory."""
    return get_voice_embedding_extractor


def _to_status_response(profile: DoctorVoiceProfile | None, runtime_ok: bool) -> VoiceProfileStatusResponse:
    if not profile or profile.status != "active" or profile.revoked_at is not None:
        return VoiceProfileStatusResponse(
            enrolled=False,
            status="not_enrolled" if not profile else profile.status,
            speechbrain_runtime_available=runtime_ok,
        )
    return VoiceProfileStatusResponse(
        enrolled=True,
        status=profile.status,
        model_name=profile.model_name,
        model_version=profile.model_version,
        duration_seconds=profile.duration_seconds,
        snr_db=profile.snr_db,
        quality_score=profile.quality_score,
        consent_given=profile.consent_given,
        consent_version=profile.consent_version,
        consent_at=profile.consent_at,
        revoked_at=profile.revoked_at,
        updated_at=profile.updated_at,
        speechbrain_runtime_available=runtime_ok,
    )


@router.get("/me", response_model=VoiceProfileStatusResponse, summary="Get current doctor's voiceprint status")
def get_my_voice_profile(
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    extractor_factory: VoiceExtractorFactory = Depends(get_voice_extractor_factory),
) -> VoiceProfileStatusResponse:
    """Inspect whether the authenticated doctor has an active encrypted voice profile."""
    profile = db.query(DoctorVoiceProfile).filter(DoctorVoiceProfile.user_id == current_user.id).first()
    extractor = extractor_factory(settings)
    runtime_ok = (
        extractor.is_available()
        if isinstance(extractor, SpeechBrainEcapaExtractor)
        else True
    )
    return _to_status_response(profile, runtime_ok)


@router.post("/enroll", response_model=VoiceProfileStatusResponse, summary="Enroll or update doctor voiceprint")
async def enroll_doctor_voice_profile(
    audio_file: UploadFile = File(..., description="10-15 second clear mono/stereo speech recording"),
    consent_given: bool = Form(...),
    consent_version: str = Form("v1.0"),
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    extractor_factory: VoiceExtractorFactory = Depends(get_voice_extractor_factory),
) -> VoiceProfileStatusResponse:
    """
    Validate 10-15 second doctor voice recording, extract encrypted SpeechBrain ECAPA-TDNN
    voiceprint vector, and discard the raw enrollment audio immediately without storing it.
    """
    if not consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit doctor biometric voiceprint consent is required before enrollment.",
        )

    validate_voice_encryption_key_configured(settings)

    raw_bytes = await audio_file.read()
    max_bytes = min(settings.max_upload_size_bytes, 15 * 1024 * 1024)
    if not raw_bytes or len(raw_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Voice enrollment audio is empty or exceeds the maximum permitted upload size.",
        )

    ext = Path(audio_file.filename or "enrollment.wav").suffix.lower().lstrip(".") or "wav"
    try:
        decoded = decode_audio_bytes_to_pcm(raw_bytes, ext)
        metrics = validate_enrollment_audio(decoded, settings)
    except AudioQualityError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    extractor = extractor_factory(settings)
    try:
        extracted = extractor.extract_embedding(decoded.samples, decoded.sample_rate)
    except VoiceModelUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    finally:
        del raw_bytes

    encrypted_blob = encrypt_embedding(extracted.vector, settings)
    now = datetime.now(timezone.utc)

    profile = db.query(DoctorVoiceProfile).filter(DoctorVoiceProfile.user_id == current_user.id).first()
    if profile:
        profile.encrypted_embedding = encrypted_blob
        profile.embedding_dim = len(extracted.vector)
        profile.model_name = extracted.model_name
        profile.model_version = extracted.model_version
        profile.sample_rate = extracted.sample_rate
        profile.duration_seconds = metrics.duration_seconds
        profile.snr_db = metrics.snr_db
        profile.rms_level = metrics.rms_level
        profile.quality_score = metrics.quality_score
        profile.consent_given = True
        profile.consent_version = consent_version.strip()[:32] or "v1.0"
        profile.consent_at = now
        profile.status = "active"
        profile.revoked_at = None
        action = "voice_profile_updated"
    else:
        profile = DoctorVoiceProfile(
            user_id=current_user.id,
            encrypted_embedding=encrypted_blob,
            embedding_dim=len(extracted.vector),
            model_name=extracted.model_name,
            model_version=extracted.model_version,
            sample_rate=extracted.sample_rate,
            duration_seconds=metrics.duration_seconds,
            snr_db=metrics.snr_db,
            rms_level=metrics.rms_level,
            quality_score=metrics.quality_score,
            consent_given=True,
            consent_version=consent_version.strip()[:32] or "v1.0",
            consent_at=now,
            status="active",
        )
        db.add(profile)
        action = "voice_profile_enrolled"

    db.add(
        ConsultationAuditLog(
            actor_user_id=current_user.id,
            action=action,
            details_json={
                "model_name": extracted.model_name,
                "duration_seconds": metrics.duration_seconds,
                "quality_score": metrics.quality_score,
                "raw_audio_stored": False,
            },
        )
    )
    db.commit()
    db.refresh(profile)
    return _to_status_response(profile, True)


@router.delete("/me", response_model=ApiMessageResponse, summary="Revoke consent and delete doctor voiceprint")
def delete_my_voice_profile(
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> ApiMessageResponse:
    """Permanently purge the authenticated doctor's stored voiceprint vector."""
    profile = db.query(DoctorVoiceProfile).filter(DoctorVoiceProfile.user_id == current_user.id).first()
    if not profile:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active voice profile found.")

    db.delete(profile)
    db.add(
        ConsultationAuditLog(
            actor_user_id=current_user.id,
            action="voice_profile_revoked_deleted",
            details_json={"user_id": current_user.id},
        )
    )
    db.commit()
    return ApiMessageResponse(message="Doctor voice profile deleted and biometric consent revoked.")


@router.get("/doctors", response_model=EnrolledDoctorListResponse, summary="List enrolled clinic doctors")
def get_enrolled_doctors_catalog(
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> EnrolledDoctorListResponse:
    """List doctors with active encrypted voiceprints available for consultation selection."""
    _ = current_user
    return EnrolledDoctorListResponse(items=list_enrolled_doctors(db))
