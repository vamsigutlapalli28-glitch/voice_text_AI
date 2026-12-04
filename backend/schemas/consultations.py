"""Pydantic schemas for Patients, Doctor Voice Enrollment, Consultations, Review, and Patient Portal."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

CONSULTATION_STATUSES = (
    "recording",
    "processing",
    "pending_review",
    "under_review",
    "approved",
    "shared_with_patient",
    "failed",
    "abandoned",
)


class PatientCreateRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=32)
    email: Optional[EmailStr] = None
    date_of_birth: Optional[str] = Field(default=None, max_length=32)
    gender: Optional[str] = Field(default=None, max_length=32)
    preferred_language: str = Field(default="auto", min_length=2, max_length=16)
    notes: Optional[str] = Field(default=None, max_length=2000)


class PatientUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=32)
    email: Optional[EmailStr] = None
    date_of_birth: Optional[str] = Field(default=None, max_length=32)
    gender: Optional[str] = Field(default=None, max_length=32)
    preferred_language: Optional[str] = Field(default=None, min_length=2, max_length=16)
    notes: Optional[str] = Field(default=None, max_length=2000)


class PatientResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    patient_code: str
    full_name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    date_of_birth: Optional[str] = None
    gender: Optional[str] = None
    preferred_language: str
    notes: Optional[str] = None
    linked_user_id: Optional[int] = None
    created_at: datetime
    updated_at: datetime


class PatientListResponse(BaseModel):
    total: int
    items: List[PatientResponse]


class VoiceProfileStatusResponse(BaseModel):
    enrolled: bool
    status: str
    model_name: Optional[str] = None
    model_version: Optional[str] = None
    duration_seconds: Optional[float] = None
    snr_db: Optional[float] = None
    quality_score: Optional[float] = None
    consent_given: bool = False
    consent_version: Optional[str] = None
    consent_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    speechbrain_runtime_available: bool = False


class EnrolledDoctorItemResponse(BaseModel):
    doctor_user_id: int
    name: str
    display_name: str
    specialty: Optional[str] = None
    model_version: str
    quality_score: float


class EnrolledDoctorListResponse(BaseModel):
    items: List[EnrolledDoctorItemResponse]


class ConsultationStartRequest(BaseModel):
    patient_id: int = Field(..., ge=1)
    title: Optional[str] = Field(default=None, max_length=255)
    chief_complaint: Optional[str] = Field(default=None, max_length=500)
    target_language: str = Field(default="en", min_length=2, max_length=16)
    language_mode: Literal["auto", "manual"] = "auto"
    patient_consent_given: bool = True
    additional_doctor_user_ids: List[int] = Field(default_factory=list)


class AddDoctorParticipantRequest(BaseModel):
    doctor_user_id: Optional[int] = Field(default=None, ge=1)
    display_name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    joined_at_offset_seconds: float = Field(default=0.0, ge=0.0)


class ConsultationParticipantResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    consultation_id: int
    role: str
    doctor_user_id: Optional[int] = None
    patient_id: Optional[int] = None
    display_name: str
    speaker_tag: str
    color_hex: str
    joined_at_offset_seconds: float
    voice_match_enabled: bool
    created_at: datetime


class ConsultationSegmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    consultation_id: int
    participant_id: Optional[int] = None
    sequence_number: int
    raw_gemini_speaker_label: str
    speaker_role: str
    speaker_display_name: str
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    detected_language: Optional[str] = None
    detected_language_name: Optional[str] = None
    original_text: str
    romanized_text: Optional[str] = None
    translated_text: Optional[str] = None
    voice_match_status: str
    matched_doctor_user_id: Optional[int] = None
    match_confidence: Optional[float] = None
    is_edited: bool
    created_at: datetime
    updated_at: datetime


class TranscriptVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    consultation_id: int
    version_number: int
    version_type: str
    edited_by_user_id: Optional[int] = None
    segments_snapshot_json: Any
    summary_notes: Optional[str] = None
    change_note: Optional[str] = None
    created_at: datetime


class SpeakerMatchReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    segment_id: Optional[int] = None
    chunk_index: Optional[int] = None
    chunk_start_seconds: Optional[float] = None
    chunk_end_seconds: Optional[float] = None
    candidate_doctor_user_id: Optional[int] = None
    similarity_score: Optional[float] = None
    decision: str
    model_version: str
    notes: Optional[str] = None
    created_at: datetime


class ConsultationAuditLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    action: str
    actor_user_id: Optional[int] = None
    details_json: Optional[Dict[str, Any]] = None
    created_at: datetime


class ConsultationSummaryResponse(BaseModel):
    id: int
    consultation_code: str
    patient_id: int
    patient_name: str
    patient_code: str
    title: str
    chief_complaint: Optional[str] = None
    target_language: str
    language_mode: str
    selected_model: str
    status: str
    current_stage: str
    duration_seconds: Optional[float] = None
    patient_consent_given: bool
    audio_retained: bool = False
    audio_deleted_at: Optional[datetime] = None
    approved_at: Optional[datetime] = None
    shared_at: Optional[datetime] = None
    warning_message: Optional[str] = None
    error_message: Optional[str] = None
    segment_count: int = 0
    participant_count: int = 0
    created_at: datetime
    updated_at: datetime


class ConsultationDetailResponse(ConsultationSummaryResponse):
    summary_notes: Optional[str] = None
    participants: List[ConsultationParticipantResponse] = Field(default_factory=list)
    segments: List[ConsultationSegmentResponse] = Field(default_factory=list)
    versions: List[TranscriptVersionResponse] = Field(default_factory=list)
    match_reviews: List[SpeakerMatchReviewResponse] = Field(default_factory=list)
    audit_logs: List[ConsultationAuditLogResponse] = Field(default_factory=list)
    raw_diarization_json: Optional[Dict[str, Any]] = None


class ConsultationListResponse(BaseModel):
    total: int
    items: List[ConsultationSummaryResponse]


class LiveChunkIdentifyResponse(BaseModel):
    consultation_id: int
    chunk_index: int
    decision: str
    speaker_role: str
    display_name: str
    matched_doctor_user_id: Optional[int] = None
    confidence: Optional[float] = None
    voice_match_status: str
    reason: str
    candidates: List[Dict[str, Any]] = Field(default_factory=list)


class UpdateConsultationSegmentRequest(BaseModel):
    original_text: Optional[str] = Field(default=None, min_length=1, max_length=20000)
    translated_text: Optional[str] = Field(default=None, max_length=20000)
    romanized_text: Optional[str] = Field(default=None, max_length=20000)
    participant_id: Optional[int] = Field(default=None, ge=1)
    speaker_display_name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    speaker_role: Optional[Literal["doctor", "patient", "unknown"]] = None
    change_note: Optional[str] = Field(default=None, max_length=255)


class ReassignRawSpeakerRequest(BaseModel):
    raw_gemini_speaker_label: str = Field(..., min_length=1, max_length=64)
    participant_id: Optional[int] = Field(default=None, ge=1)
    speaker_display_name: str = Field(..., min_length=1, max_length=120)
    speaker_role: Literal["doctor", "patient", "unknown"]


class ApproveConsultationRequest(BaseModel):
    summary_notes: Optional[str] = Field(default=None, max_length=10000)
    share_with_patient: bool = True
    change_note: Optional[str] = Field(default="Doctor approved transcript", max_length=255)


class PatientPortalConsultationResponse(BaseModel):
    id: int
    consultation_code: str
    title: str
    chief_complaint: Optional[str] = None
    status: str
    patient_name: str
    patient_code: str
    doctor_names: List[str]
    target_language: str
    duration_seconds: Optional[float] = None
    summary_notes: Optional[str] = None
    approved_at: Optional[datetime] = None
    shared_at: Optional[datetime] = None
    segments: List[ConsultationSegmentResponse] = Field(default_factory=list)
    created_at: datetime


class PatientPortalListResponse(BaseModel):
    total: int
    items: List[PatientPortalConsultationResponse]
