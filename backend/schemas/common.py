"""Shared Pydantic schemas for Level 2 API contracts and OpenAPI documentation."""

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator


class HealthResponse(BaseModel):
    """Response model for system health and runtime dependency diagnostics."""

    status: str = Field(..., examples=["healthy"])
    service: str = Field(..., examples=["VoiceText AI"])
    version: str = Field(..., examples=["0.2.0"])
    environment: str = Field(..., examples=["development"])
    online_only: bool = Field(
        default=True,
        description="Confirms strictly online AI processing with zero offline speech engines.",
    )
    database_connected: bool = Field(
        default=False,
        description="Whether PostgreSQL / configured database responded to SELECT 1.",
    )
    gemini_configured: bool = Field(
        ...,
        description="Whether a non-placeholder backend Gemini API key is present.",
    )
    voice_embedding_key_configured: bool = Field(
        default=False,
        description="Whether dedicated VOICE_EMBEDDING_KEY is configured.",
    )
    pytorch_available: bool = Field(
        default=False,
        description="Whether PyTorch CPU runtime is importable.",
    )
    speechbrain_available: bool = Field(
        default=False,
        description="Whether SpeechBrain ECAPA-TDNN runtime is importable.",
    )
    voice_model_loaded: bool = Field(
        default=False,
        description="Whether ECAPA-TDNN classifier is already loaded in memory.",
    )
    voice_model_cache_ready: bool = Field(
        default=False,
        description="Whether cached ECAPA-TDNN weights exist on disk.",
    )
    voice_identification_ready: bool = Field(
        default=False,
        description="True only when PyTorch, SpeechBrain, and encryption key requirements are satisfied.",
    )
    default_model: str = Field(..., examples=["gemini-3.5-transcribe"])
    text_model: str = Field(default="gemini-3.8-flash", examples=["gemini-3.8-flash"])
    storage_ready: bool = Field(..., description="Whether temporary upload/output directories exist.")
    timestamp: datetime


class VoiceReadinessResponse(BaseModel):
    """Detailed readiness diagnostics for Gemini, Database, and SpeechBrain Voice ID."""

    backend_status: str
    voice_status: str  # ready | degraded | unavailable
    database_connected: bool
    gemini_configured: bool
    voice_embedding_key_configured: bool
    pytorch_available: bool
    speechbrain_available: bool
    voice_model_loaded: bool
    voice_model_cache_ready: bool
    voice_model_source: str
    last_load_error: Optional[str] = None
    timestamp: datetime


class ErrorResponse(BaseModel):
    """Standardized error payload returned by centralized exception handlers."""

    status_code: int
    error_code: str
    detail: Any
    timestamp: datetime


class LanguageItem(BaseModel):
    """Metadata describing a supported transcription language."""

    code: str = Field(..., description="ISO-639-1 language code", examples=["te"])
    name: str = Field(..., examples=["Telugu"])
    native_name: str = Field(..., examples=["తెలుగు"])
    region: str = Field(..., examples=["India"])
    auto_detect_supported: bool = True
    notes: Optional[str] = None


class LanguageListResponse(BaseModel):
    """Response model for GET /api/languages."""

    total: int
    default_model: str
    disclaimer: str
    languages: List[LanguageItem]


class AuthRegisterRequest(BaseModel):
    """User registration request payload."""

    name: str = Field(..., min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    role: Literal["doctor", "patient"] = "doctor"
    specialty: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=32)

    @field_validator("name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must contain at least 2 characters.")
        return cleaned


class AuthLoginRequest(BaseModel):
    """User login request payload."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


class TranslationRequest(BaseModel):
    """Request payload for text translation."""

    text: str = Field(..., min_length=1, max_length=50000)
    source_language: Optional[str] = Field(default="auto", max_length=16)
    target_language: str = Field(..., min_length=2, max_length=64)
    transcription_id: Optional[int] = Field(default=None, ge=1)


class ApiMessageResponse(BaseModel):
    """Generic API status message response."""

    message: str
    details: Optional[Dict[str, Any]] = None
