"""End-to-end Doctor-Patient Consultation lifecycle, Gemini diarization + SpeechBrain reconciliation, versioning, and privacy cleanup."""

from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence
import uuid

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from config import Settings
from database.models import (
    Consultation,
    ConsultationAuditLog,
    ConsultationParticipant,
    ConsultationSpeakerSegment,
    DoctorVoiceProfile,
    Patient,
    SpeakerMatchReview,
    TranscriptVersion,
    User,
)
from schemas.consultations import (
    AddDoctorParticipantRequest,
    ApproveConsultationRequest,
    ConsultationDetailResponse,
    ConsultationParticipantResponse,
    ConsultationSegmentResponse,
    ConsultationStartRequest,
    ConsultationSummaryResponse,
    EnrolledDoctorItemResponse,
    LiveChunkIdentifyResponse,
    PatientPortalConsultationResponse,
    ReassignRawSpeakerRequest,
    UpdateConsultationSegmentRequest,
)
from services.audio_service import cleanup_temp_file
from services.gemini_service import (
    GeminiClientFactory,
    create_gemini_client,
    generate_gemini_diarized_audio,
    resolve_audio_mime_type,
)
from services.language_service import resolve_language_metadata
from services.multilingual_service import stage_private_conversation_audio
from services.patient_service import get_patient_or_404
from services.speaker_matching_service import (
    ChunkSpeakerMatchResult,
    EnrolledDoctorVoice,
    load_active_enrolled_doctors,
    match_pcm_against_doctors,
)
from services.speaker_service import parse_diarized_segments
from services.translation_service import translate_transcript_text
from services.transliteration_service import ROMANIZATION_LANGUAGE_SPECS, transliterate_to_roman
from services.voice_embedding_service import (
    AudioQualityError,
    DecodedPcmAudio,
    VoiceEmbeddingExtractor,
    decode_audio_bytes_to_pcm,
    slice_pcm_segment,
)

logger = logging.getLogger("voicetext_ai.consultations")

PATIENT_ACCESSIBLE_STATUSES = {"approved", "shared_with_patient"}
EDITABLE_STATUSES = {"pending_review", "under_review", "approved", "shared_with_patient"}
PARTICIPANT_COLOR_PALETTE = [
    "#38bdf8",
    "#34d399",
    "#a78bfa",
    "#f59e0b",
    "#f472b6",
    "#60a5fa",
]


def _format_doctor_display(name: str) -> str:
    cleaned = (name or "Doctor").strip()
    return cleaned if cleaned.lower().startswith("dr.") else f"Dr. {cleaned}"


def _generate_consultation_code(db: Session) -> str:
    prefix = datetime.now(timezone.utc).strftime("%Y%m%d")
    for _ in range(10):
        candidate = f"CON-{prefix}-{uuid.uuid4().hex[:5].upper()}"
        if not db.query(Consultation).filter(Consultation.consultation_code == candidate).first():
            return candidate
    return f"CON-{prefix}-{uuid.uuid4().hex[:8].upper()}"


def _log_audit(
    db: Session,
    *,
    consultation_id: Optional[int],
    actor_user_id: Optional[int],
    action: str,
    details: Optional[Dict[str, Any]] = None,
) -> None:
    db.add(
        ConsultationAuditLog(
            consultation_id=consultation_id,
            actor_user_id=actor_user_id,
            action=action,
            details_json=details or {},
        )
    )


def cleanup_consultation_audio_file(
    db: Session,
    consultation: Consultation,
    *,
    actor_user_id: Optional[int],
    reason: str,
) -> bool:
    """Delete temporary audio from disk immediately and record disposal audit trail."""
    had_path = bool(consultation.audio_path)
    if consultation.audio_path:
        cleanup_temp_file(Path(consultation.audio_path))
        consultation.audio_path = None
    if had_path or consultation.audio_deleted_at is None:
        consultation.audio_deleted_at = datetime.now(timezone.utc)
        _log_audit(
            db,
            consultation_id=consultation.id,
            actor_user_id=actor_user_id,
            action="temp_audio_deleted",
            details={"reason": reason},
        )
    return had_path


def cleanup_stale_temporary_audio(db: Session, settings: Settings) -> int:
    """Purge stale temporary audio files left behind by abandoned/failed consultations."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=settings.audio_cleanup_abandon_hours)
    stale = (
        db.query(Consultation)
        .filter(
            Consultation.audio_path.isnot(None),
            Consultation.status.in_(["recording", "failed", "abandoned"]),
            Consultation.updated_at <= cutoff,
        )
        .all()
    )
    cleaned = 0
    for consult in stale:
        if consult.status == "recording":
            consult.status = "abandoned"
            consult.current_stage = "abandoned"
        if cleanup_consultation_audio_file(db, consult, actor_user_id=None, reason="stale_cleanup"):
            cleaned += 1
    if cleaned:
        db.commit()
    return cleaned


def _next_version_number(db: Session, consultation_id: int) -> int:
    latest = (
        db.query(TranscriptVersion.version_number)
        .filter(TranscriptVersion.consultation_id == consultation_id)
        .order_by(TranscriptVersion.version_number.desc())
        .first()
    )
    return (latest[0] + 1) if latest else 1


def _build_segments_snapshot(segments: Sequence[ConsultationSpeakerSegment]) -> List[Dict[str, Any]]:
    return [
        {
            "id": seg.id,
            "sequence_number": seg.sequence_number,
            "participant_id": seg.participant_id,
            "raw_gemini_speaker_label": seg.raw_gemini_speaker_label,
            "speaker_role": seg.speaker_role,
            "speaker_display_name": seg.speaker_display_name,
            "start_time": seg.start_time,
            "end_time": seg.end_time,
            "detected_language": seg.detected_language,
            "original_text": seg.original_text,
            "romanized_text": seg.romanized_text,
            "translated_text": seg.translated_text,
            "voice_match_status": seg.voice_match_status,
            "match_confidence": seg.match_confidence,
        }
        for seg in segments
    ]


def _load_consultation_full(db: Session, consultation_id: int) -> Consultation:
    db.expire_all()
    consultation = (
        db.query(Consultation)
        .options(
            joinedload(Consultation.patient),
            joinedload(Consultation.participants),
            joinedload(Consultation.segments),
            joinedload(Consultation.versions),
            joinedload(Consultation.match_reviews),
            joinedload(Consultation.audit_logs),
        )
        .filter(Consultation.id == consultation_id)
        .first()
    )
    if not consultation:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consultation not found.")
    return consultation


def _is_patient_linked_to_user(patient: Patient, user: User) -> bool:
    if patient.linked_user_id is not None and patient.linked_user_id == user.id:
        return True
    if patient.email and user.email and patient.email.strip().lower() == user.email.strip().lower():
        return True
    return False


def assert_consultation_access(
    consultation: Consultation,
    user: User,
    *,
    require_doctor_write: bool = False,
) -> None:
    """Enforce role and ownership access rules between doctors and patients."""
    role = (user.role or "doctor").lower()
    if role == "admin":
        return

    if role == "patient":
        if require_doctor_write:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only authorized doctors may modify consultation records.",
            )
        if not _is_patient_linked_to_user(consultation.patient, user):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You do not have permission to view another patient's consultation.",
            )
        if consultation.status not in PATIENT_ACCESSIBLE_STATUSES:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This consultation transcript is still pending doctor approval.",
            )
        return

    # Doctor role access: creator or active consultation participant
    is_creator = consultation.created_by_user_id == user.id
    is_participant = any(p.doctor_user_id == user.id for p in consultation.participants)
    if not (is_creator or is_participant):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to access this consultation.",
        )


def serialize_consultation_summary(consultation: Consultation) -> ConsultationSummaryResponse:
    return ConsultationSummaryResponse(
        id=consultation.id,
        consultation_code=consultation.consultation_code,
        patient_id=consultation.patient_id,
        patient_name=consultation.patient.full_name,
        patient_code=consultation.patient.patient_code,
        title=consultation.title,
        chief_complaint=consultation.chief_complaint,
        target_language=consultation.target_language,
        language_mode=consultation.language_mode,
        selected_model=consultation.selected_model,
        status=consultation.status,
        current_stage=consultation.current_stage,
        duration_seconds=consultation.duration_seconds,
        patient_consent_given=consultation.patient_consent_given,
        audio_retained=bool(consultation.audio_path),
        audio_deleted_at=consultation.audio_deleted_at,
        approved_at=consultation.approved_at,
        shared_at=consultation.shared_at,
        warning_message=consultation.warning_message,
        error_message=consultation.error_message,
        segment_count=len(consultation.segments),
        participant_count=len(consultation.participants),
        created_at=consultation.created_at,
        updated_at=consultation.updated_at,
    )


def serialize_consultation_detail(
    consultation: Consultation,
    *,
    viewer_role: str = "doctor",
) -> ConsultationDetailResponse:
    summary = serialize_consultation_summary(consultation)
    is_patient = (viewer_role or "doctor").lower() == "patient"
    return ConsultationDetailResponse(
        **summary.model_dump(),
        summary_notes=consultation.summary_notes,
        participants=[ConsultationParticipantResponse.model_validate(p) for p in consultation.participants],
        segments=[ConsultationSegmentResponse.model_validate(s) for s in consultation.segments],
        versions=[] if is_patient else [v for v in consultation.versions],
        match_reviews=[] if is_patient else [r for r in consultation.match_reviews],
        audit_logs=[] if is_patient else [a for a in consultation.audit_logs],
        raw_diarization_json=None if is_patient else consultation.raw_diarization_json,
    )


def serialize_patient_portal_item(consultation: Consultation) -> PatientPortalConsultationResponse:
    doctors = [
        p.display_name
        for p in consultation.participants
        if p.role in {"primary_doctor", "additional_doctor"}
    ]
    return PatientPortalConsultationResponse(
        id=consultation.id,
        consultation_code=consultation.consultation_code,
        title=consultation.title,
        chief_complaint=consultation.chief_complaint,
        status=consultation.status,
        patient_name=consultation.patient.full_name,
        patient_code=consultation.patient.patient_code,
        doctor_names=doctors or ["Attending Physician"],
        target_language=consultation.target_language,
        duration_seconds=consultation.duration_seconds,
        summary_notes=consultation.summary_notes,
        approved_at=consultation.approved_at,
        shared_at=consultation.shared_at,
        segments=[ConsultationSegmentResponse.model_validate(s) for s in consultation.segments],
        created_at=consultation.created_at,
    )


def list_enrolled_doctors(db: Session) -> List[EnrolledDoctorItemResponse]:
    """Return active consented doctors who have enrolled their SpeechBrain voiceprint."""
    profiles = (
        db.query(DoctorVoiceProfile)
        .options(joinedload(DoctorVoiceProfile.user))
        .filter(
            DoctorVoiceProfile.status == "active",
            DoctorVoiceProfile.consent_given.is_(True),
            DoctorVoiceProfile.revoked_at.is_(None),
        )
        .order_by(DoctorVoiceProfile.updated_at.desc())
        .all()
    )
    items: List[EnrolledDoctorItemResponse] = []
    for profile in profiles:
        if not profile.user or (profile.user.role or "doctor").lower() not in {"doctor", "admin"}:
            continue
        items.append(
            EnrolledDoctorItemResponse(
                doctor_user_id=profile.user.id,
                name=profile.user.name,
                display_name=_format_doctor_display(profile.user.name),
                specialty=profile.user.specialty,
                model_version=profile.model_version,
                quality_score=profile.quality_score,
            )
        )
    return items


def start_consultation(
    db: Session,
    *,
    payload: ConsultationStartRequest,
    current_user: User,
    settings: Settings,
) -> ConsultationDetailResponse:
    """Create a live consultation session linking patient, attending doctor(s), and consent."""
    cleanup_stale_temporary_audio(db, settings)

    if not payload.patient_consent_given:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Patient recording consent is required before starting a consultation.",
        )

    patient = get_patient_or_404(db, payload.patient_id)
    target_code, _ = resolve_language_metadata(payload.target_language)
    now = datetime.now(timezone.utc)
    default_title = f"Consultation: {patient.full_name}"
    if payload.chief_complaint:
        default_title = f"{patient.full_name} — {payload.chief_complaint[:60]}"

    consult = Consultation(
        consultation_code=_generate_consultation_code(db),
        patient_id=patient.id,
        created_by_user_id=current_user.id,
        title=(payload.title or "").strip() or default_title,
        chief_complaint=payload.chief_complaint.strip() if payload.chief_complaint else None,
        target_language=target_code or "en",
        language_mode=payload.language_mode,
        selected_model=settings.effective_transcribe_model,
        status="recording",
        current_stage="recording",
        recording_started_at=now,
        patient_consent_given=True,
        patient_consent_at=now,
    )
    db.add(consult)
    db.flush()

    db.add(
        ConsultationParticipant(
            consultation_id=consult.id,
            role="primary_doctor",
            doctor_user_id=current_user.id,
            display_name=_format_doctor_display(current_user.name),
            speaker_tag=f"doctor_{current_user.id}",
            color_hex=PARTICIPANT_COLOR_PALETTE[0],
            joined_at_offset_seconds=0.0,
            added_by_user_id=current_user.id,
            voice_match_enabled=True,
        )
    )
    db.add(
        ConsultationParticipant(
            consultation_id=consult.id,
            role="patient",
            patient_id=patient.id,
            display_name=f"Patient ({patient.full_name})",
            speaker_tag=f"patient_{patient.id}",
            color_hex=PARTICIPANT_COLOR_PALETTE[1],
            joined_at_offset_seconds=0.0,
            added_by_user_id=current_user.id,
            voice_match_enabled=False,
        )
    )

    seen_doc_ids = {current_user.id}
    palette_idx = 2
    for extra_id in payload.additional_doctor_user_ids:
        if extra_id in seen_doc_ids:
            continue
        extra_doc = db.query(User).filter(User.id == extra_id).first()
        if not extra_doc or (extra_doc.role or "doctor").lower() not in {"doctor", "admin"}:
            continue
        seen_doc_ids.add(extra_id)
        db.add(
            ConsultationParticipant(
                consultation_id=consult.id,
                role="additional_doctor",
                doctor_user_id=extra_doc.id,
                display_name=_format_doctor_display(extra_doc.name),
                speaker_tag=f"doctor_{extra_doc.id}",
                color_hex=PARTICIPANT_COLOR_PALETTE[palette_idx % len(PARTICIPANT_COLOR_PALETTE)],
                joined_at_offset_seconds=0.0,
                added_by_user_id=current_user.id,
                voice_match_enabled=True,
            )
        )
        palette_idx += 1

    _log_audit(
        db,
        consultation_id=consult.id,
        actor_user_id=current_user.id,
        action="consultation_started",
        details={"patient_id": patient.id, "patient_consent_given": True},
    )
    db.commit()
    loaded = _load_consultation_full(db, consult.id)
    return serialize_consultation_detail(loaded, viewer_role=current_user.role)


def add_doctor_mid_consultation(
    db: Session,
    *,
    consultation_id: int,
    payload: AddDoctorParticipantRequest,
    current_user: User,
) -> ConsultationDetailResponse:
    """Add an enrolled or guest doctor mid-consultation without interrupting recording."""
    consult = _load_consultation_full(db, consultation_id)
    assert_consultation_access(consult, current_user, require_doctor_write=True)

    if consult.status in {"failed", "abandoned"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot add a doctor to a closed or abandoned consultation.",
        )

    if payload.doctor_user_id is None and not (payload.display_name or "").strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either an enrolled doctor account or a doctor's display name.",
        )

    existing_doc_ids = {p.doctor_user_id for p in consult.participants if p.doctor_user_id is not None}
    if payload.doctor_user_id is not None:
        if payload.doctor_user_id in existing_doc_ids:
            return serialize_consultation_detail(consult, viewer_role=current_user.role)
        target_doc = db.query(User).filter(User.id == payload.doctor_user_id).first()
        if not target_doc or (target_doc.role or "doctor").lower() not in {"doctor", "admin"}:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Doctor account not found.")
        display_name = _format_doctor_display(target_doc.name)
        speaker_tag = f"doctor_{target_doc.id}"
        doc_uid = target_doc.id
        voice_enabled = True
    else:
        display_name = _format_doctor_display(payload.display_name or "")
        speaker_tag = f"doctor_guest_{uuid.uuid4().hex[:6]}"
        doc_uid = None
        voice_enabled = False

    color = PARTICIPANT_COLOR_PALETTE[len(consult.participants) % len(PARTICIPANT_COLOR_PALETTE)]
    participant = ConsultationParticipant(
        consultation_id=consult.id,
        role="additional_doctor",
        doctor_user_id=doc_uid,
        display_name=display_name,
        speaker_tag=speaker_tag,
        color_hex=color,
        joined_at_offset_seconds=payload.joined_at_offset_seconds,
        added_by_user_id=current_user.id,
        voice_match_enabled=voice_enabled,
    )
    db.add(participant)
    _log_audit(
        db,
        consultation_id=consult.id,
        actor_user_id=current_user.id,
        action="doctor_added_mid_consultation",
        details={
            "doctor_user_id": doc_uid,
            "display_name": display_name,
            "joined_at_offset_seconds": payload.joined_at_offset_seconds,
        },
    )
    db.commit()
    return serialize_consultation_detail(_load_consultation_full(db, consult.id), viewer_role=current_user.role)


def process_live_identification_chunk(
    db: Session,
    *,
    consultation_id: int,
    chunk_bytes: bytes,
    filename: str,
    chunk_index: int,
    start_seconds: Optional[float],
    end_seconds: Optional[float],
    current_user: User,
    settings: Settings,
    extractor: VoiceEmbeddingExtractor,
) -> LiveChunkIdentifyResponse:
    """Identify speaker in a live microphone chunk without interrupting consultation recording."""
    consult = _load_consultation_full(db, consultation_id)
    assert_consultation_access(consult, current_user, require_doctor_write=True)

    ext = Path(filename or "chunk.wav").suffix.lower().lstrip(".") or "wav"
    try:
        decoded = decode_audio_bytes_to_pcm(chunk_bytes, ext)
    except AudioQualityError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    participant_doc_ids = [
        p.doctor_user_id
        for p in consult.participants
        if p.role in {"primary_doctor", "additional_doctor"} and p.doctor_user_id is not None and p.voice_match_enabled
    ]
    enrolled_doctors = load_active_enrolled_doctors(db, settings, doctor_user_ids=participant_doc_ids)

    match_result = match_pcm_against_doctors(
        decoded=decoded,
        enrolled_doctors=enrolled_doctors,
        extractor=extractor,
        settings=settings,
    )

    patient_participant = next((p for p in consult.participants if p.role == "patient"), None)
    final_display = match_result.display_name
    final_role = match_result.speaker_role
    if match_result.speaker_role == "patient" and patient_participant:
        final_display = patient_participant.display_name

    db.add(
        SpeakerMatchReview(
            consultation_id=consult.id,
            chunk_index=chunk_index,
            chunk_start_seconds=start_seconds,
            chunk_end_seconds=end_seconds,
            candidate_doctor_user_id=match_result.matched_doctor_user_id
            or (match_result.candidates[0].doctor_user_id if match_result.candidates else None),
            similarity_score=match_result.confidence,
            decision=match_result.decision,
            model_version=getattr(extractor, "model_version", "speechbrain/spkrec-ecapa-voxceleb"),
            notes=match_result.reason[:255],
        )
    )
    db.commit()

    return LiveChunkIdentifyResponse(
        consultation_id=consult.id,
        chunk_index=chunk_index,
        decision=match_result.decision,
        speaker_role=final_role,
        display_name=final_display,
        matched_doctor_user_id=match_result.matched_doctor_user_id,
        confidence=match_result.confidence,
        voice_match_status=match_result.voice_match_status,
        reason=match_result.reason,
        candidates=[
            {
                "doctor_user_id": c.doctor_user_id,
                "display_name": c.display_name,
                "similarity_score": c.similarity_score,
            }
            for c in match_result.candidates
        ],
    )


def _correlate_live_chunk_match(
    *,
    start_time: Optional[float],
    end_time: Optional[float],
    reviews: Sequence[SpeakerMatchReview],
) -> Optional[SpeakerMatchReview]:
    """Find best overlapping live chunk verification decision for a Gemini segment window."""
    if start_time is None or end_time is None:
        return None
    best_review: Optional[SpeakerMatchReview] = None
    best_overlap = 0.0
    for r in reviews:
        if r.chunk_start_seconds is None or r.chunk_end_seconds is None:
            continue
        overlap = min(end_time, r.chunk_end_seconds) - max(start_time, r.chunk_start_seconds)
        if overlap > best_overlap:
            best_overlap = overlap
            best_review = r
    return best_review


async def complete_consultation_recording(
    db: Session,
    *,
    consultation_id: int,
    audio_file: UploadFile,
    duration_seconds: Optional[float],
    target_language: Optional[str],
    language_mode: Optional[str],
    current_user: User,
    settings: Settings,
    client_factory: GeminiClientFactory = create_gemini_client,
    extractor: Optional[VoiceEmbeddingExtractor] = None,
) -> ConsultationDetailResponse:
    """
    Finalize live consultation recording, run Gemini multi-speaker diarized transcription,
    reconcile speakers against enrolled SpeechBrain voiceprints, generate translations/romanization,
    store immutable AI version v1, and transition to pending_review.
    """
    consult = _load_consultation_full(db, consultation_id)
    assert_consultation_access(consult, current_user, require_doctor_write=True)

    if consult.status in {"failed", "abandoned"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot upload audio for a failed or abandoned consultation.",
        )

    if target_language:
        code, _ = resolve_language_metadata(target_language)
        if code:
            consult.target_language = code
    if language_mode in {"auto", "manual"}:
        consult.language_mode = language_mode

    staged_path, safe_name, ext, size_bytes, wav_duration = await stage_private_conversation_audio(
        upload=audio_file,
        settings=settings,
        client_duration_seconds=duration_seconds,
    )

    consult.audio_path = str(staged_path)
    consult.duration_seconds = wav_duration or duration_seconds
    consult.recording_ended_at = datetime.now(timezone.utc)
    consult.status = "processing"
    consult.current_stage = "transcribing_diarization"
    db.commit()

    warnings: List[str] = []

    try:
        mime_type = resolve_audio_mime_type(ext)
        extracted = generate_gemini_diarized_audio(
            settings=settings,
            model=consult.selected_model,
            audio_path=staged_path,
            mime_type=mime_type,
            file_size_bytes=size_bytes,
            language_hint=consult.target_language if consult.language_mode == "manual" else None,
            operation="consultation_diarization",
            client_factory=client_factory,
        )

        parsed = parse_diarized_segments(
            extracted,
            settings=settings,
            explicit_language=consult.target_language if consult.language_mode == "manual" else None,
            skip_language_ai=True,
            client_factory=client_factory,
        )

        # Decode uploaded audio for slice-level SpeechBrain verification if possible
        decoded_full: Optional[DecodedPcmAudio] = None
        if extractor is not None:
            try:
                decoded_full = decode_audio_bytes_to_pcm(staged_path.read_bytes(), ext)
            except AudioQualityError as exc:
                warnings.append(f"Segment-level biometric slicing skipped ({exc}). Using live chunk evidence where captured.")

        participant_doc_ids = [
            p.doctor_user_id
            for p in consult.participants
            if p.role in {"primary_doctor", "additional_doctor"} and p.doctor_user_id is not None and p.voice_match_enabled
        ]
        enrolled_doctors: List[EnrolledDoctorVoice] = load_active_enrolled_doctors(
            db, settings, doctor_user_ids=participant_doc_ids
        )
        participant_by_doctor_id: Dict[int, ConsultationParticipant] = {
            p.doctor_user_id: p
            for p in consult.participants
            if p.doctor_user_id is not None
        }
        patient_participant = next((p for p in consult.participants if p.role == "patient"), None)

        live_reviews = [r for r in consult.match_reviews if r.chunk_index is not None]
        raw_turns_snapshot: List[Dict[str, Any]] = []
        segment_match_results: List[Optional[ChunkSpeakerMatchResult]] = []
        raw_label_doc_votes: Dict[str, Dict[int, List[float]]] = {}
        raw_label_non_doc_counts: Dict[str, int] = {}
        unknown_participant_by_raw_label: Dict[str, ConsultationParticipant] = {}

        # First pass: evaluate voice biometrics on each segment without guessing
        model_unavailable_noted = False
        for seg in parsed.segments:
            match_res: Optional[ChunkSpeakerMatchResult] = None
            raw_turns_snapshot.append(
                {
                    "sequence_number": seg.sequence_number,
                    "speaker_label": seg.speaker_label,
                    "start_time": seg.start_time,
                    "end_time": seg.end_time,
                    "text": seg.original_text,
                    "language": seg.detected_language,
                }
            )

            if decoded_full is not None and extractor is not None and seg.start_time is not None and seg.end_time is not None:
                sliced = slice_pcm_segment(decoded_full, seg.start_time, seg.end_time)
                if sliced.samples:
                    match_res = match_pcm_against_doctors(
                        decoded=sliced,
                        enrolled_doctors=enrolled_doctors,
                        extractor=extractor,
                        settings=settings,
                    )
                    if match_res.decision == "model_unavailable" and not model_unavailable_noted:
                        warnings.append(match_res.reason)
                        model_unavailable_noted = True
            segment_match_results.append(match_res)

            if match_res and match_res.decision == "matched" and match_res.matched_doctor_user_id is not None:
                raw_label_doc_votes.setdefault(seg.speaker_label, {}).setdefault(
                    match_res.matched_doctor_user_id, []
                ).append(match_res.confidence or 0.0)
            elif match_res and match_res.decision == "unknown":
                raw_label_non_doc_counts[seg.speaker_label] = raw_label_non_doc_counts.get(seg.speaker_label, 0) + 1

            # Also check live chunk evidence recorded while mic was active
            if match_res is None or match_res.voice_match_status == "unavailable":
                overlap_review = _correlate_live_chunk_match(
                    start_time=seg.start_time,
                    end_time=seg.end_time,
                    reviews=live_reviews,
                )
                if overlap_review and overlap_review.decision == "matched" and overlap_review.candidate_doctor_user_id:
                    raw_label_doc_votes.setdefault(seg.speaker_label, {}).setdefault(
                        overlap_review.candidate_doctor_user_id, []
                    ).append(overlap_review.similarity_score or 0.0)

        # Resolve speaker-cluster defaults safely without collapsing distinct doctors
        raw_label_dominant_doc: Dict[str, Optional[int]] = {}
        for raw_label, votes_by_doc in raw_label_doc_votes.items():
            best_doc_id = None
            best_avg = -1.0
            for doc_id, scores in votes_by_doc.items():
                avg = sum(scores) / len(scores)
                if avg > best_avg:
                    best_avg = avg
                    best_doc_id = doc_id
            raw_label_dominant_doc[raw_label] = best_doc_id

        # Identify which single non-doctor speaker cluster corresponds cleanly to Patient vs Unknown Speaker
        non_doc_labels = [
            lbl
            for lbl in {s.speaker_label for s in parsed.segments}
            if lbl not in raw_label_dominant_doc
        ]

        # Clear prior segments on re-upload if any
        for old_seg in list(consult.segments):
            db.delete(old_seg)
        db.flush()

        consult.raw_diarization_json = {
            "speaker_count_detected": len({s.speaker_label for s in parsed.segments}),
            "diarization_status": parsed.diarization_status,
            "warning_message": parsed.warning_message,
            "raw_turns": raw_turns_snapshot,
        }

        created_segments: List[ConsultationSpeakerSegment] = []
        translation_failures = 0
        romanization_failures = 0
        for idx, parsed_seg in enumerate(parsed.segments):
            match_res = segment_match_results[idx]
            raw_lbl = parsed_seg.speaker_label

            assigned_participant: Optional[ConsultationParticipant] = None
            speaker_role = "unknown"
            speaker_display_name = raw_lbl
            matched_doc_uid: Optional[int] = None
            match_confidence: Optional[float] = None
            voice_status = "unmatched"

            if match_res and match_res.decision == "matched" and match_res.matched_doctor_user_id in participant_by_doctor_id:
                assigned_participant = participant_by_doctor_id[match_res.matched_doctor_user_id]
                speaker_role = "doctor"
                speaker_display_name = assigned_participant.display_name
                matched_doc_uid = assigned_participant.doctor_user_id
                match_confidence = match_res.confidence
                voice_status = "matched"
            elif match_res and match_res.decision == "uncertain":
                speaker_role = "unknown"
                speaker_display_name = match_res.display_name
                match_confidence = match_res.confidence
                voice_status = "uncertain"
            elif raw_lbl in raw_label_dominant_doc and raw_label_dominant_doc[raw_lbl] in participant_by_doctor_id:
                doc_id = raw_label_dominant_doc[raw_lbl]
                assigned_participant = participant_by_doctor_id[doc_id]  # type: ignore[index]
                speaker_role = "doctor"
                speaker_display_name = assigned_participant.display_name
                matched_doc_uid = assigned_participant.doctor_user_id
                scores = raw_label_doc_votes[raw_lbl][doc_id]  # type: ignore[index]
                match_confidence = round(sum(scores) / len(scores), 4) if scores else None
                voice_status = "matched"
            elif match_res and match_res.voice_match_status == "unavailable":
                # Honest unavailable voice model: keep raw Gemini separation cleanly without faking doctor IDs
                voice_status = "unavailable"
                if patient_participant and len(non_doc_labels) == 1 and raw_lbl == non_doc_labels[0]:
                    assigned_participant = patient_participant
                    speaker_role = "patient"
                    speaker_display_name = patient_participant.display_name
                else:
                    speaker_role = "unknown"
                    speaker_display_name = raw_lbl
            else:
                # Non-doctor turn: assign Patient if this is the primary non-doctor voice, otherwise Unknown Speaker
                if patient_participant and non_doc_labels and raw_lbl == non_doc_labels[0]:
                    assigned_participant = patient_participant
                    speaker_role = "patient"
                    speaker_display_name = patient_participant.display_name
                    voice_status = "matched" if match_res and match_res.decision == "unknown" else "unmatched"
                    match_confidence = match_res.confidence if match_res else None
                else:
                    unknown_p = unknown_participant_by_raw_label.get(raw_lbl)
                    if not unknown_p:
                        tag = f"unknown_{len(unknown_participant_by_raw_label) + 1}_{uuid.uuid4().hex[:4]}"
                        label_num = len(unknown_participant_by_raw_label) + 1
                        unknown_p = ConsultationParticipant(
                            consultation_id=consult.id,
                            role="unknown_speaker",
                            display_name=f"Unknown Speaker {label_num}",
                            speaker_tag=tag,
                            color_hex=PARTICIPANT_COLOR_PALETTE[
                                (len(consult.participants) + label_num) % len(PARTICIPANT_COLOR_PALETTE)
                            ],
                            joined_at_offset_seconds=parsed_seg.start_time or 0.0,
                            added_by_user_id=current_user.id,
                            voice_match_enabled=False,
                        )
                        db.add(unknown_p)
                        db.flush()
                        unknown_participant_by_raw_label[raw_lbl] = unknown_p
                    assigned_participant = unknown_p
                    speaker_role = "unknown"
                    speaker_display_name = unknown_p.display_name
                    voice_status = match_res.voice_match_status if match_res else "unmatched"
                    match_confidence = match_res.confidence if match_res else None

            det_code = parsed_seg.detected_language
            det_name = parsed_seg.detected_language_name

            translated_text: Optional[str] = None
            romanized_text: Optional[str] = None
            if consult.target_language:
                if det_code and det_code.lower() == consult.target_language.lower():
                    translated_text = parsed_seg.original_text
                else:
                    try:
                        t_res = translate_transcript_text(
                            text=parsed_seg.original_text,
                            target_language=consult.target_language,
                            source_language=det_code or "auto",
                            settings=settings,
                            client_factory=client_factory,
                        )
                        translated_text = t_res.translated_text
                    except Exception:  # noqa: BLE001
                        translated_text = None
                        translation_failures += 1

            if det_code and det_code.lower() in ROMANIZATION_LANGUAGE_SPECS:
                try:
                    r_res = transliterate_to_roman(
                        text=parsed_seg.original_text,
                        language=det_code.lower(),
                        settings=settings,
                        client_factory=client_factory,
                    )
                    romanized_text = r_res.romanized_text
                except Exception:  # noqa: BLE001
                    romanized_text = None
                    romanization_failures += 1

            seg_row = ConsultationSpeakerSegment(
                consultation_id=consult.id,
                participant_id=assigned_participant.id if assigned_participant else None,
                sequence_number=parsed_seg.sequence_number,
                raw_gemini_speaker_label=raw_lbl,
                speaker_role=speaker_role,
                speaker_display_name=speaker_display_name,
                start_time=parsed_seg.start_time,
                end_time=parsed_seg.end_time,
                detected_language=det_code,
                detected_language_name=det_name,
                original_text=parsed_seg.original_text,
                romanized_text=romanized_text,
                translated_text=translated_text,
                voice_match_status=voice_status,
                matched_doctor_user_id=matched_doc_uid,
                match_confidence=match_confidence,
                is_edited=False,
            )
            db.add(seg_row)
            db.flush()
            created_segments.append(seg_row)

            if match_res is not None:
                db.add(
                    SpeakerMatchReview(
                        consultation_id=consult.id,
                        segment_id=seg_row.id,
                        chunk_start_seconds=parsed_seg.start_time,
                        chunk_end_seconds=parsed_seg.end_time,
                        candidate_doctor_user_id=match_res.matched_doctor_user_id
                        or (match_res.candidates[0].doctor_user_id if match_res.candidates else None),
                        similarity_score=match_res.confidence,
                        decision=match_res.decision,
                        model_version=getattr(extractor, "model_version", "speechbrain/spkrec-ecapa-voxceleb"),
                        notes=match_res.reason[:255],
                    )
                )

        # Immutable AI Original Transcript Version (v1)
        db.add(
            TranscriptVersion(
                consultation_id=consult.id,
                version_number=_next_version_number(db, consult.id),
                version_type="ai_original",
                edited_by_user_id=current_user.id,
                segments_snapshot_json=_build_segments_snapshot(created_segments),
                summary_notes=consult.summary_notes,
                change_note="Initial Gemini diarized transcript with voice identity reconciliation",
            )
        )

        if translation_failures > 0:
            warnings.append(
                f"Transcription succeeded, but translation failed for {translation_failures} turn(s) due to temporary Gemini availability."
            )
        if romanization_failures > 0:
            warnings.append(
                f"Romanized transliteration could not complete for {romanization_failures} turn(s); original transcript was preserved."
            )

        combined_warnings = [w for w in [parsed.warning_message, *warnings] if w]
        consult.warning_message = " | ".join(dict.fromkeys(combined_warnings)) if combined_warnings else None
        consult.status = "pending_review"
        consult.current_stage = "pending_review"
        consult.error_message = None

        _log_audit(
            db,
            consultation_id=consult.id,
            actor_user_id=current_user.id,
            action="transcription_completed",
            details={"segment_count": len(created_segments)},
        )
        db.commit()
    except HTTPException as exc:
        cleanup_consultation_audio_file(db, consult, actor_user_id=current_user.id, reason="processing_failed")
        consult.status = "failed"
        consult.current_stage = "failed"
        consult.error_message = str(exc.detail)
        db.commit()
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Consultation processing failed for id=%s: %s", consult.id, type(exc).__name__)
        cleanup_consultation_audio_file(db, consult, actor_user_id=current_user.id, reason="processing_failed")
        consult.status = "failed"
        consult.current_stage = "failed"
        consult.error_message = "Consultation transcription failed safely and temporary audio was cleaned up."
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=consult.error_message,
        ) from exc

    return serialize_consultation_detail(_load_consultation_full(db, consult.id), viewer_role=current_user.role)


def update_consultation_segment(
    db: Session,
    *,
    consultation_id: int,
    segment_id: int,
    payload: UpdateConsultationSegmentRequest,
    current_user: User,
) -> ConsultationDetailResponse:
    """Edit transcript text or speaker assignment for one turn and record a new draft version."""
    consult = _load_consultation_full(db, consultation_id)
    assert_consultation_access(consult, current_user, require_doctor_write=True)
    if consult.status not in EDITABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only transcribed consultations can be edited.",
        )

    seg = next((s for s in consult.segments if s.id == segment_id), None)
    if not seg:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Transcript segment not found.")

    if payload.original_text is not None:
        seg.original_text = payload.original_text.strip()
    if payload.translated_text is not None:
        seg.translated_text = payload.translated_text.strip() or None
    if payload.romanized_text is not None:
        seg.romanized_text = payload.romanized_text.strip() or None

    speaker_changed = False
    if payload.participant_id is not None:
        participant = next((p for p in consult.participants if p.id == payload.participant_id), None)
        if not participant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consultation participant not found.")
        seg.participant_id = participant.id
        seg.speaker_display_name = participant.display_name
        seg.speaker_role = "doctor" if participant.role in {"primary_doctor", "additional_doctor"} else (
            "patient" if participant.role == "patient" else "unknown"
        )
        seg.matched_doctor_user_id = participant.doctor_user_id
        seg.voice_match_status = "manual_override"
        speaker_changed = True
    else:
        if payload.speaker_display_name is not None:
            seg.speaker_display_name = payload.speaker_display_name.strip()
            seg.voice_match_status = "manual_override"
            speaker_changed = True
        if payload.speaker_role is not None:
            seg.speaker_role = payload.speaker_role
            seg.voice_match_status = "manual_override"
            speaker_changed = True

    seg.is_edited = True
    if consult.status == "pending_review":
        consult.status = "under_review"
        consult.current_stage = "under_review"

    if speaker_changed:
        db.add(
            SpeakerMatchReview(
                consultation_id=consult.id,
                segment_id=seg.id,
                candidate_doctor_user_id=seg.matched_doctor_user_id,
                decision="manual_correction",
                notes=f"Doctor manually assigned speaker to {seg.speaker_display_name}"[:255],
            )
        )

    db.flush()
    db.add(
        TranscriptVersion(
            consultation_id=consult.id,
            version_number=_next_version_number(db, consult.id),
            version_type="doctor_draft",
            edited_by_user_id=current_user.id,
            segments_snapshot_json=_build_segments_snapshot(consult.segments),
            summary_notes=consult.summary_notes,
            change_note=payload.change_note or f"Edited turn #{seg.sequence_number}",
        )
    )
    _log_audit(
        db,
        consultation_id=consult.id,
        actor_user_id=current_user.id,
        action="transcript_segment_edited",
        details={"segment_id": seg.id, "speaker_changed": speaker_changed},
    )
    db.commit()
    return serialize_consultation_detail(_load_consultation_full(db, consult.id), viewer_role=current_user.role)


def bulk_reassign_raw_speaker(
    db: Session,
    *,
    consultation_id: int,
    payload: ReassignRawSpeakerRequest,
    current_user: User,
) -> ConsultationDetailResponse:
    """Reassign every segment matching a raw Gemini speaker label cleanly in one review action."""
    consult = _load_consultation_full(db, consultation_id)
    assert_consultation_access(consult, current_user, require_doctor_write=True)

    participant: Optional[ConsultationParticipant] = None
    if payload.participant_id is not None:
        participant = next((p for p in consult.participants if p.id == payload.participant_id), None)
        if not participant:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Consultation participant not found.")

    matched_count = 0
    for seg in consult.segments:
        if seg.raw_gemini_speaker_label == payload.raw_gemini_speaker_label:
            seg.participant_id = participant.id if participant else None
            seg.speaker_display_name = participant.display_name if participant else payload.speaker_display_name.strip()
            seg.speaker_role = payload.speaker_role
            seg.matched_doctor_user_id = participant.doctor_user_id if participant else None
            seg.voice_match_status = "manual_override"
            seg.is_edited = True
            matched_count += 1

    if matched_count == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No transcript segments found with label '{payload.raw_gemini_speaker_label}'.",
        )

    if consult.status == "pending_review":
        consult.status = "under_review"
        consult.current_stage = "under_review"

    db.add(
        TranscriptVersion(
            consultation_id=consult.id,
            version_number=_next_version_number(db, consult.id),
            version_type="doctor_draft",
            edited_by_user_id=current_user.id,
            segments_snapshot_json=_build_segments_snapshot(consult.segments),
            summary_notes=consult.summary_notes,
            change_note=f"Reassigned {payload.raw_gemini_speaker_label} -> {payload.speaker_display_name.strip()}",
        )
    )
    _log_audit(
        db,
        consultation_id=consult.id,
        actor_user_id=current_user.id,
        action="bulk_speaker_reassigned",
        details={
            "raw_label": payload.raw_gemini_speaker_label,
            "new_display_name": payload.speaker_display_name.strip(),
            "count": matched_count,
        },
    )
    db.commit()
    return serialize_consultation_detail(_load_consultation_full(db, consult.id), viewer_role=current_user.role)


def approve_consultation(
    db: Session,
    *,
    consultation_id: int,
    payload: ApproveConsultationRequest,
    current_user: User,
) -> ConsultationDetailResponse:
    """
    Doctor approves & saves consultation transcript, snapshots approved version,
    optionally shares with patient portal, and immediately deletes temporary consultation audio.
    """
    consult = _load_consultation_full(db, consultation_id)
    assert_consultation_access(consult, current_user, require_doctor_write=True)

    if not consult.segments:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot approve an empty consultation with zero transcribed segments.",
        )

    if payload.summary_notes is not None:
        consult.summary_notes = payload.summary_notes.strip() or None

    now = datetime.now(timezone.utc)
    consult.approved_by_user_id = current_user.id
    consult.approved_at = now
    if payload.share_with_patient:
        consult.status = "shared_with_patient"
        consult.current_stage = "shared_with_patient"
        consult.shared_at = now
    else:
        consult.status = "approved"
        consult.current_stage = "approved"

    # Strict temporary audio deletion upon doctor approval
    cleanup_consultation_audio_file(db, consult, actor_user_id=current_user.id, reason="doctor_approved")

    db.add(
        TranscriptVersion(
            consultation_id=consult.id,
            version_number=_next_version_number(db, consult.id),
            version_type="approved_snapshot",
            edited_by_user_id=current_user.id,
            segments_snapshot_json=_build_segments_snapshot(consult.segments),
            summary_notes=consult.summary_notes,
            change_note=payload.change_note or "Approved by doctor",
        )
    )
    _log_audit(
        db,
        consultation_id=consult.id,
        actor_user_id=current_user.id,
        action="consultation_approved",
        details={"share_with_patient": payload.share_with_patient, "audio_deleted": True},
    )
    db.commit()
    return serialize_consultation_detail(_load_consultation_full(db, consult.id), viewer_role=current_user.role)


def abandon_or_delete_consultation(
    db: Session,
    *,
    consultation_id: int,
    current_user: User,
    hard_delete: bool = False,
) -> Dict[str, Any]:
    """Abandon or permanently remove a consultation while cleaning up any temporary audio."""
    consult = _load_consultation_full(db, consultation_id)
    assert_consultation_access(consult, current_user, require_doctor_write=True)

    cleanup_consultation_audio_file(
        db,
        consult,
        actor_user_id=current_user.id,
        reason="deleted" if hard_delete else "abandoned",
    )
    if hard_delete:
        code = consult.consultation_code
        db.delete(consult)
        db.commit()
        return {"message": f"Consultation {code} deleted and temporary audio purged."}

    consult.status = "abandoned"
    consult.current_stage = "abandoned"
    _log_audit(
        db,
        consultation_id=consult.id,
        actor_user_id=current_user.id,
        action="consultation_abandoned",
        details={"audio_deleted": True},
    )
    db.commit()
    return {"message": f"Consultation {consult.consultation_code} abandoned and temporary audio deleted."}


def list_doctor_consultations(
    db: Session,
    *,
    current_user: User,
    search: str = "",
    status_filter: str = "",
    limit: int = 50,
) -> List[ConsultationSummaryResponse]:
    """List consultations accessible to the logged-in doctor."""
    participant_subquery = (
        db.query(ConsultationParticipant.consultation_id)
        .filter(ConsultationParticipant.doctor_user_id == current_user.id)
    )
    query = (
        db.query(Consultation)
        .options(
            joinedload(Consultation.patient),
            joinedload(Consultation.participants),
            joinedload(Consultation.segments),
        )
        .join(Patient, Consultation.patient_id == Patient.id)
    )
    if (current_user.role or "doctor").lower() != "admin":
        query = query.filter(
            or_(
                Consultation.created_by_user_id == current_user.id,
                Consultation.id.in_(participant_subquery),
            )
        )
    if status_filter and status_filter.lower() != "all":
        query = query.filter(Consultation.status == status_filter.strip().lower())
    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Consultation.title.ilike(term),
                Consultation.consultation_code.ilike(term),
                Patient.full_name.ilike(term),
                Patient.patient_code.ilike(term),
                Patient.phone.ilike(term),
            )
        )

    rows = query.order_by(Consultation.created_at.desc()).limit(max(1, min(limit, 100))).all()
    return [serialize_consultation_summary(row) for row in rows]


def list_patient_portal_consultations(
    db: Session,
    *,
    current_user: User,
) -> List[PatientPortalConsultationResponse]:
    """Return ONLY approved/shared consultations belonging strictly to the logged-in patient."""
    matching_patients = (
        db.query(Patient.id)
        .filter(
            or_(
                Patient.linked_user_id == current_user.id,
                Patient.email == current_user.email.strip().lower(),
            )
        )
        .all()
    )
    patient_ids = [row[0] for row in matching_patients]
    if not patient_ids:
        return []

    rows = (
        db.query(Consultation)
        .options(
            joinedload(Consultation.patient),
            joinedload(Consultation.participants),
            joinedload(Consultation.segments),
        )
        .filter(
            Consultation.patient_id.in_(patient_ids),
            Consultation.status.in_(list(PATIENT_ACCESSIBLE_STATUSES)),
        )
        .order_by(Consultation.created_at.desc())
        .all()
    )
    return [serialize_patient_portal_item(row) for row in rows]
