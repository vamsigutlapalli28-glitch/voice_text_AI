"""Pydantic schemas for Level 8 translation, AI analysis, and document export."""

from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field

from schemas.transcription import TranscriptSegment


class TranslationResponse(BaseModel):
    """Response model for POST /api/translate."""

    transcription_id: Optional[int] = None
    source_language: Optional[str] = None
    target_language: str
    target_language_name: Optional[str] = None
    translated_text: str
    model_used: str
    created_at: datetime


class AnalyzeTranscriptRequest(BaseModel):
    """Request payload for online punctuation formatting, summarization, and keywords."""

    text: str = Field(..., min_length=1, max_length=60000)
    transcription_id: Optional[int] = Field(default=None, ge=1)
    include_punctuation: bool = True
    include_summary: bool = True
    include_keywords: bool = True


class AnalyzeTranscriptResponse(BaseModel):
    """Response payload for POST /api/analyze."""

    transcription_id: Optional[int] = None
    formatted_text: Optional[str] = None
    summary: Optional[str] = None
    keywords: List[str] = Field(default_factory=list)
    model_used: str
    created_at: datetime


class ExportTranscriptRequest(BaseModel):
    """Request payload for exporting an in-session transcript to TXT, PDF, or DOCX."""

    format: Literal["txt", "pdf", "docx"] = "txt"
    filename: str = Field(default="transcript", min_length=1, max_length=255)
    transcript_text: str = Field(..., min_length=1, max_length=100000)
    detected_language: Optional[str] = None
    detected_language_name: Optional[str] = None
    selected_model: Optional[str] = None
    audio_duration: Optional[float] = None
    summary_text: Optional[str] = None
    keywords: List[str] = Field(default_factory=list)
    translated_text: Optional[str] = None
    translated_language: Optional[str] = None
    romanized_text: Optional[str] = None
    segments: List[TranscriptSegment] = Field(default_factory=list)
