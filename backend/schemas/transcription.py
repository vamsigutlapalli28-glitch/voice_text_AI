"""Pydantic schemas for online AI transcription requests and responses."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class TranscriptSegment(BaseModel):
    """Optional timed or speaker-attributed segment returned by compatible models."""

    id: Optional[str | int] = None
    start: Optional[float] = None
    end: Optional[float] = None
    text: str
    speaker: Optional[str] = None


class TranscriptionResponse(BaseModel):
    """Structured response returned by /api/transcribe and /api/transcribe/live."""

    id: Optional[int] = Field(
        default=None,
        description="Persisted database ID when authenticated; null for anonymous requests.",
    )
    filename: str
    transcript_text: str
    detected_language: Optional[str] = Field(
        default=None,
        description="ISO-639-1 code of detected or specified spoken language.",
        examples=["en", "te", "hi"],
    )
    detected_language_name: Optional[str] = Field(
        default=None,
        description="Human-readable language name if known.",
        examples=["English", "Telugu", "Hindi"],
    )
    language_source: str = Field(
        ...,
        description="Whether language was auto-detected by the AI model or explicitly supplied.",
        examples=["auto-detected", "user-selected"],
    )
    confidence: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Estimated confidence score (0.0-1.0) when provided by the selected model.",
    )
    selected_model: str = Field(..., examples=["gemini-3.5-transcribe"])
    audio_duration_seconds: Optional[float] = Field(default=None, ge=0.0)
    file_size_bytes: int = Field(..., ge=1)
    processing_status: str = Field(default="completed")
    transcription_mode: str = Field(
        default="online_batch",
        description="Indicates online batch transcription (not real-time WebSocket streaming).",
    )
    supports_diarization: bool = False
    supports_timestamps: bool = False
    segments: List[TranscriptSegment] = Field(default_factory=list)
    usage: Optional[Dict[str, Any]] = None
    disclaimer: str
    created_at: datetime


class TranscriptionRecordDetail(BaseModel):
    """Persisted user transcript and metadata returned by history endpoints."""

    id: int
    user_id: int
    filename: str
    transcript_text: str
    detected_language: Optional[str] = None
    detected_language_name: Optional[str] = None
    language_source: str = "auto-detected"
    confidence: Optional[float] = None
    selected_model: str
    audio_duration: Optional[float] = None
    processing_status: str
    transcription_mode: str = "online_batch"
    file_size_bytes: Optional[int] = None
    segments: List[TranscriptSegment] = Field(default_factory=list)
    summary_text: Optional[str] = None
    keywords: List[str] = Field(default_factory=list)
    translated_text: Optional[str] = None
    translated_language: Optional[str] = None
    romanized_text: Optional[str] = None
    created_at: datetime


class TranscriptionListResponse(BaseModel):
    """Paginated list of user transcripts returned by GET /api/transcriptions."""

    total: int
    limit: int
    offset: int
    items: List[TranscriptionRecordDetail]
