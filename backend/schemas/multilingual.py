"""Pydantic schemas for the Multilingual Voice Assistant & Multi-Speaker API."""

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator


CONVERSATION_PIPELINE_STAGES: List[str] = [
    "uploading",
    "validating",
    "detecting_speakers",
    "transcribing",
    "identifying_languages",
    "translating",
    "saving",
    "completed",
]


class SegmentTranslationResponse(BaseModel):
    """Translation entry attached to a single chronological conversation segment."""

    id: int
    segment_id: int
    target_language: str
    target_language_name: Optional[str] = None
    translated_text: str
    translation_status: str = "completed"
    model_used: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class ConversationSpeakerResponse(BaseModel):
    """Detected speaker entity with editable display name and speaking stats."""

    id: int
    conversation_id: int
    speaker_key: str = "speaker_1"
    speaker_label: str
    display_name: str
    color_hex: str
    preferred_language: Optional[str] = None
    segment_count: int = 0
    total_duration_seconds: Optional[float] = None
    detected_languages: List[str] = Field(default_factory=list)
    created_at: datetime


class ConversationSegmentResponse(BaseModel):
    """Chronological speaker-attributed utterance with original and translated text."""

    id: int
    conversation_id: int
    speaker_id: int
    speaker_key: str = "speaker_1"
    speaker_label: str
    speaker_display_name: str
    speaker_color: str
    sequence_number: int
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    detected_language: Optional[str] = None
    detected_language_name: Optional[str] = None
    original_text: str
    romanized_text: Optional[str] = None
    confidence: Optional[float] = None
    translations: List[SegmentTranslationResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ConversationSummaryResponse(BaseModel):
    """Summary card representation of a saved conversation."""

    id: int
    user_id: int
    title: str
    source_filename: str
    target_language: str
    language_mode: str
    auto_translate: bool
    status: str
    current_stage: str
    speaker_count: int
    segment_count: int = 0
    experimental_speaker_warning: bool = False
    duration_seconds: Optional[float] = None
    file_size_bytes: Optional[int] = None
    selected_model: str
    warning_message: Optional[str] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime


class ConversationStatsResponse(BaseModel):
    """Aggregated Multilingual Voice Assistant metrics for the logged-in user."""

    total_recordings: int = 0
    processed_conversations: int = 0
    total_speakers_detected: int = 0


class ConversationListResponse(BaseModel):
    """Response payload for GET /api/multilingual/conversations."""

    total: int
    stats: ConversationStatsResponse
    items: List[ConversationSummaryResponse]


class ConversationDetailResponse(ConversationSummaryResponse):
    """Full conversation workspace payload including ordered speakers and segments."""

    has_timestamps: bool = False
    audio_available: bool = False
    diarization_status: str = "diarized"
    speaker_attribution_missing: bool = False
    speakers: List[ConversationSpeakerResponse] = Field(default_factory=list)
    segments: List[ConversationSegmentResponse] = Field(default_factory=list)


class ConversationStatusResponse(BaseModel):
    """Stage-based processing progress returned by GET /conversations/{id}/status."""

    id: int
    status: str
    current_stage: str
    stage_index: int
    total_stages: int
    stages: List[str] = Field(default_factory=lambda: list(CONVERSATION_PIPELINE_STAGES))
    speaker_count: int = 0
    experimental_speaker_warning: bool = False
    warning_message: Optional[str] = None
    error_message: Optional[str] = None
    updated_at: datetime


class SpeakerUpdateRequest(BaseModel):
    """Update a detected speaker's display name or preferred language."""

    display_name: str = Field(..., min_length=1, max_length=100)
    preferred_language: Optional[str] = Field(default=None, max_length=16)

    @field_validator("display_name")
    @classmethod
    def clean_display_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Speaker display name cannot be empty.")
        return cleaned


class SegmentUpdateRequest(BaseModel):
    """Edit original transcription text and/or reassign the segment's speaker."""

    original_text: Optional[str] = Field(default=None, min_length=1, max_length=20000)
    speaker_id: Optional[int] = Field(default=None, ge=1)

    @field_validator("original_text")
    @classmethod
    def clean_text(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Segment transcription text cannot be empty.")
        return cleaned


class SegmentLanguageUpdateRequest(BaseModel):
    """Correct a segment's detected language code or name."""

    language: str = Field(..., min_length=2, max_length=32)


class TranslateConversationRequest(BaseModel):
    """Translate all segments of a conversation into target_language."""

    target_language: str = Field(default="en", min_length=2, max_length=32)
    force: bool = False


class TranslateSegmentRequest(BaseModel):
    """Translate or retranslate an individual conversation segment."""

    target_language: str = Field(default="en", min_length=2, max_length=32)


class RomanizeConversationRequest(BaseModel):
    """Romanize all eligible non-Latin-script segments of a conversation."""

    force: bool = False


class RomanizeSegmentRequest(BaseModel):
    """Romanize or re-romanize an individual conversation segment into Latin script."""

    language: Optional[str] = Field(default=None, min_length=2, max_length=32)


ConversationExportFormat = Literal["txt", "pdf", "docx", "srt", "vtt"]
