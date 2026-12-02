"""Supported languages router."""

from fastapi import APIRouter, Depends, Query

from config import Settings, get_settings
from schemas.common import LanguageItem, LanguageListResponse
from services.language_service import LANGUAGE_DISCLAIMER, list_supported_languages

router = APIRouter(prefix="/api", tags=["Languages"])


@router.get(
    "/languages",
    response_model=LanguageListResponse,
    summary="List supported speech-to-text languages",
    description="Returns supported languages for online AI transcription along with accuracy notes.",
)
def get_languages(
    search: str | None = Query(default=None, max_length=50, description="Optional filter by name or code"),
    settings: Settings = Depends(get_settings),
) -> LanguageListResponse:
    """Return supported multilingual transcription options."""
    languages = list_supported_languages()
    if search:
        term = search.strip().lower()
        languages = [
            lang
            for lang in languages
            if term in lang.name.lower()
            or term in lang.native_name.lower()
            or term == lang.code.lower()
        ]

    return LanguageListResponse(
        total=len(languages),
        default_model=settings.openai_transcription_model,
        disclaimer=LANGUAGE_DISCLAIMER,
        languages=languages,
    )
