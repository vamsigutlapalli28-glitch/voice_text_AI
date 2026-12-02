"""Pydantic schemas for Romanized Indian language transliteration."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, Field


class TransliterationLanguageItem(BaseModel):
    """Metadata describing a supported Indian language for Romanization."""

    code: str
    roman_code: str
    name: str
    native_name: str
    roman_label: str


class TransliterationLanguageListResponse(BaseModel):
    """Response payload for GET /api/transliterate/languages."""

    total: int
    languages: List[TransliterationLanguageItem]


class TransliterationRequest(BaseModel):
    """Request payload for POST /api/transliterate."""

    text: str = Field(..., min_length=1, max_length=50000)
    language: str = Field(
        ...,
        min_length=2,
        max_length=64,
        description="Indian language code or name (e.g. te, te-roman, Telugu, hi, ta, kn, ml, bn, mr, gu).",
    )
    transcription_id: Optional[int] = Field(default=None, ge=1)


class TransliterationResponse(BaseModel):
    """Response payload for POST /api/transliterate."""

    transcription_id: Optional[int] = None
    language_code: str
    language_name: str
    native_name: str
    original_text: str
    romanized_text: str
    model_used: str
    created_at: datetime
