"""Medical Consultation, Live Voice Matching, Doctor Review/Approval, Export, and Patient Portal APIs."""

from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy.orm import Session

from api.transcription import get_client_factory
from api.voice_profiles import VoiceExtractorFactory, get_voice_extractor_factory
from config import Settings, get_settings
from database.db import get_db
from database.models import User
from schemas.common import ApiMessageResponse
from schemas.consultations import (
    AddDoctorParticipantRequest,
    ApproveConsultationRequest,
    ConsultationDetailResponse,
    ConsultationListResponse,
    ConsultationStartRequest,
    LiveChunkIdentifyResponse,
    PatientPortalListResponse,
    ReassignRawSpeakerRequest,
    UpdateConsultationSegmentRequest,
)
from security.auth_security import get_current_user, require_doctor_user
from services.consultation_export_service import generate_consultation_export
from services.consultation_service import (
    _load_consultation_full,
    abandon_or_delete_consultation,
    add_doctor_mid_consultation,
    approve_consultation,
    assert_consultation_access,
    bulk_reassign_raw_speaker,
    complete_consultation_recording,
    list_doctor_consultations,
    list_patient_portal_consultations,
    process_live_identification_chunk,
    serialize_consultation_detail,
    start_consultation,
    update_consultation_segment,
)
from services.gemini_service import GeminiClientFactory

router = APIRouter(prefix="/api/consultations", tags=["Consultations"])


@router.get("", response_model=ConsultationListResponse, summary="List consultations for authenticated doctor")
def get_consultations(
    search: str = Query(default="", max_length=120),
    status_filter: str = Query(default="all", alias="status", max_length=32),
    limit: int = Query(default=50, ge=1, le=100),
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> ConsultationListResponse:
    """List doctor consultations with optional patient name/code/status filters."""
    items = list_doctor_consultations(db, current_user=current_user, search=search, status_filter=status_filter, limit=limit)
    return ConsultationListResponse(total=len(items), items=items)


@router.get(
    "/patient-portal",
    response_model=PatientPortalListResponse,
    summary="List approved & shared consultations for logged-in patient",
)
def get_patient_portal_consultations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PatientPortalListResponse:
    """Return ONLY approved/shared consultations belonging strictly to the authenticated patient."""
    items = list_patient_portal_consultations(db, current_user=current_user)
    return PatientPortalListResponse(total=len(items), items=items)


@router.post(
    "",
    response_model=ConsultationDetailResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Start a new doctor-patient consultation recording session",
)
def create_consultation_session(
    payload: ConsultationStartRequest,
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> ConsultationDetailResponse:
    """Initialize a consultation linked to a registered patient, consent record, and attending doctor(s)."""
    return start_consultation(db, payload=payload, current_user=current_user, settings=settings)


@router.get("/{consultation_id}", response_model=ConsultationDetailResponse, summary="Get consultation detail")
def get_consultation_detail(
    consultation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConsultationDetailResponse:
    """Retrieve full consultation details with strict doctor/patient role and approval isolation."""
    consult = _load_consultation_full(db, consultation_id)
    assert_consultation_access(consult, current_user, require_doctor_write=False)
    return serialize_consultation_detail(consult, viewer_role=current_user.role)


@router.post(
    "/{consultation_id}/participants/add-doctor",
    response_model=ConsultationDetailResponse,
    summary="Add attending doctor mid-consultation without stopping microphone",
)
def add_doctor_participant(
    consultation_id: int,
    payload: AddDoctorParticipantRequest,
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> ConsultationDetailResponse:
    """Register another enrolled or guest doctor mid-consultation seamlessly."""
    return add_doctor_mid_consultation(
        db,
        consultation_id=consultation_id,
        payload=payload,
        current_user=current_user,
    )


@router.post(
    "/{consultation_id}/identify-chunk",
    response_model=LiveChunkIdentifyResponse,
    summary="Identify active doctor voice in live microphone chunk",
)
async def identify_live_chunk(
    consultation_id: int,
    audio_chunk: UploadFile = File(..., description="Short live microphone PCM WAV chunk (>= 1.5s)"),
    chunk_index: int = Form(0),
    start_seconds: Optional[float] = Form(None),
    end_seconds: Optional[float] = Form(None),
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    extractor_factory: VoiceExtractorFactory = Depends(get_voice_extractor_factory),
) -> LiveChunkIdentifyResponse:
    """Perform provisional SpeechBrain cosine similarity matching without stopping live mic recording."""
    raw = await audio_chunk.read()
    if not raw or len(raw) > 10 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Live identification audio chunk is empty or exceeds 10 MB.",
        )
    extractor = extractor_factory(settings)
    return process_live_identification_chunk(
        db,
        consultation_id=consultation_id,
        chunk_bytes=raw,
        filename=audio_chunk.filename or "chunk.wav",
        chunk_index=chunk_index,
        start_seconds=start_seconds,
        end_seconds=end_seconds,
        current_user=current_user,
        settings=settings,
        extractor=extractor,
    )


@router.post(
    "/{consultation_id}/complete-recording",
    response_model=ConsultationDetailResponse,
    summary="Upload full consultation recording for Gemini diarization & voice-identity reconciliation",
)
async def complete_consultation(
    consultation_id: int,
    audio_file: UploadFile = File(..., description="Full consultation recording uploaded after Stop Consultation"),
    duration_seconds: Optional[float] = Form(None),
    target_language: Optional[str] = Form(None),
    language_mode: Optional[str] = Form(None),
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    extractor_factory: VoiceExtractorFactory = Depends(get_voice_extractor_factory),
) -> ConsultationDetailResponse:
    """Transcribe multi-speaker consultation audio via Gemini and reconcile against enrolled doctor voiceprints."""
    extractor = extractor_factory(settings)
    return await complete_consultation_recording(
        db,
        consultation_id=consultation_id,
        audio_file=audio_file,
        duration_seconds=duration_seconds,
        target_language=target_language,
        language_mode=language_mode,
        current_user=current_user,
        settings=settings,
        client_factory=client_factory,
        extractor=extractor,
    )


@router.patch(
    "/{consultation_id}/segments/{segment_id}",
    response_model=ConsultationDetailResponse,
    summary="Edit consultation transcript segment or reassign speaker",
)
def patch_consultation_segment(
    consultation_id: int,
    segment_id: int,
    payload: UpdateConsultationSegmentRequest,
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> ConsultationDetailResponse:
    """Update segment text or speaker assignment and store a new versioned doctor draft."""
    return update_consultation_segment(
        db,
        consultation_id=consultation_id,
        segment_id=segment_id,
        payload=payload,
        current_user=current_user,
    )


@router.post(
    "/{consultation_id}/speakers/reassign",
    response_model=ConsultationDetailResponse,
    summary="Bulk reassign all turns matching a raw Gemini speaker label",
)
def reassign_raw_speaker_cluster(
    consultation_id: int,
    payload: ReassignRawSpeakerRequest,
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> ConsultationDetailResponse:
    """Reassign all segments belonging to e.g. 'Speaker 2' to the confirmed participant."""
    return bulk_reassign_raw_speaker(
        db,
        consultation_id=consultation_id,
        payload=payload,
        current_user=current_user,
    )


@router.post(
    "/{consultation_id}/approve",
    response_model=ConsultationDetailResponse,
    summary="Approve & Save verified transcript and immediately purge temporary audio",
)
def approve_and_save_consultation(
    consultation_id: int,
    payload: ApproveConsultationRequest,
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> ConsultationDetailResponse:
    """Finalize doctor review, create approved snapshot, share with patient if requested, and delete temp audio."""
    return approve_consultation(
        db,
        consultation_id=consultation_id,
        payload=payload,
        current_user=current_user,
    )


@router.get("/{consultation_id}/export", summary="Export consultation report as PDF, DOCX, or TXT")
def export_consultation_document(
    consultation_id: int,
    format: str = Query(default="pdf", pattern="^(pdf|docx|txt)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Download formatted consultation report (patients can export only approved/shared consultations)."""
    consult = _load_consultation_full(db, consultation_id)
    assert_consultation_access(consult, current_user, require_doctor_write=False)
    payload_bytes, media_type, filename = generate_consultation_export(consult, format)
    return Response(
        content=payload_bytes,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/{consultation_id}/abandon",
    response_model=ApiMessageResponse,
    summary="Abandon active/failed consultation and purge temporary audio",
)
def abandon_consultation_session(
    consultation_id: int,
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> ApiMessageResponse:
    """Mark consultation abandoned and delete any temporary audio file from storage."""
    res = abandon_or_delete_consultation(
        db,
        consultation_id=consultation_id,
        current_user=current_user,
        hard_delete=False,
    )
    return ApiMessageResponse(message=res["message"])


@router.delete(
    "/{consultation_id}",
    response_model=ApiMessageResponse,
    summary="Delete consultation record and purge temporary audio",
)
def delete_consultation_record(
    consultation_id: int,
    current_user: User = Depends(require_doctor_user),
    db: Session = Depends(get_db),
) -> ApiMessageResponse:
    """Delete consultation record permanently and purge any temporary audio."""
    res = abandon_or_delete_consultation(
        db,
        consultation_id=consultation_id,
        current_user=current_user,
        hard_delete=True,
    )
    return ApiMessageResponse(message=res["message"])
