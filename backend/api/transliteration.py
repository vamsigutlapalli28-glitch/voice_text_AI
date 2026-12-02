"""Dedicated Romanized Indian language transliteration API routes powered by Google Gemini."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from config import Settings, get_settings
from database.db import get_db
from database.models import TranscriptionMetadata, User
from schemas.transliteration import (
    TransliterationLanguageListResponse,
    TransliterationRequest,
    TransliterationResponse,
)
from security.auth_security import get_optional_current_user
from services.gemini_service import GeminiClientFactory, create_gemini_client
from services.history_service import get_user_transcription_by_id
from services.transliteration_service import (
    list_romanization_languages,
    transliterate_to_roman,
)

router = APIRouter(prefix="/api/transliterate", tags=["Transliteration"])


def get_translit_client_factory() -> GeminiClientFactory:
    """FastAPI dependency returning the Gemini client factory for transliteration."""
    return create_gemini_client


@router.get(
    "/languages",
    response_model=TransliterationLanguageListResponse,
    summary="List supported Indian languages for Romanization",
)
def get_romanization_languages() -> TransliterationLanguageListResponse:
    """Return Indian languages supported for native-to-Roman transliteration."""
    languages = list_romanization_languages()
    return TransliterationLanguageListResponse(total=len(languages), languages=languages)


@router.post(
    "",
    response_model=TransliterationResponse,
    summary="Convert Indian script text to Romanized Latin script",
    description=(
        "Converts Telugu, Hindi, Tamil, Kannada, Malayalam, Bengali, Marathi, or Gujarati text "
        "into readable Roman/Latin letters without translating meaning into English."
    ),
)
def transliterate_text(
    payload: TransliterationRequest,
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_translit_client_factory),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> TransliterationResponse:
    """Transliterate Indian language text to Roman script and optionally persist metadata."""
    record = None
    if payload.transcription_id is not None:
        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication is required to save transliteration to a stored transcript.",
            )
        record = get_user_transcription_by_id(db, current_user.id, payload.transcription_id)
        if not record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Transcription not found.",
            )

    result = transliterate_to_roman(
        text=payload.text,
        language=payload.language,
        settings=settings,
        transcription_id=payload.transcription_id,
        client_factory=client_factory,
    )

    if record is not None:
        meta = record.metadata_entry
        if meta is None:
            meta = TranscriptionMetadata(transcription_id=record.id)
            db.add(meta)
        meta.romanized_text = result.romanized_text
        db.commit()

    return result
