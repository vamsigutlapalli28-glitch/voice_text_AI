"""Shared Pydantic schemas for Level 2 API contracts and OpenAPI documentation."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, EmailStr, Field, field_validator


class HealthResponse(BaseModel):
    """Response model for system health check."""

    status: str = Field(..., examples=["healthy"])
    service: str = Field(..., examples=["VoiceText AI"])
    version: str = Field(..., examples=["0.2.0"])
    environment: str = Field(..., examples=["development"])
    online_only: bool = Field(
        default=True,
        description="Confirms strictly online AI processing with zero offline speech engines.",
    )
    openai_configured: bool = Field(
        ...,
        description="Whether a non-placeholder backend OpenAI API key is present.",
    )
    default_model: str = Field(..., examples=["gpt-transcribe"])
    storage_ready: bool = Field(..., description="Whether temporary upload/output directories exist.")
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
