"""Online AI transcript translation API routes powered by Google Gemini."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from api.transcription import get_client_factory
from config import Settings, get_settings
from database.db import get_db
from database.models import TranscriptionMetadata, User
from schemas.advanced import TranslationResponse
from schemas.common import TranslationRequest
from security.auth_security import get_optional_current_user
from services.gemini_service import GeminiClientFactory
from services.history_service import get_user_transcription_by_id
from services.translation_service import translate_transcript_text

router = APIRouter(prefix="/api", tags=["Translation"])


@router.post(
    "/translate",
    response_model=TranslationResponse,
    summary="Translate transcribed text",
    description="Translates transcribed text into the selected target language via online Google Gemini API.",
)
def translate_text(
    payload: TranslationRequest,
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> TranslationResponse:
    """Translate transcript text as a separate online AI operation."""
    record = None
    if payload.transcription_id is not None:
        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication is required to save a translation to a stored transcript.",
            )
        record = get_user_transcription_by_id(db, current_user.id, payload.transcription_id)
        if not record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Transcription not found.",
            )

    result = translate_transcript_text(
        text=payload.text,
        target_language=payload.target_language,
        source_language=payload.source_language,
        settings=settings,
        transcription_id=payload.transcription_id,
        client_factory=client_factory,
    )

    if record is not None:
        meta = record.metadata_entry
        if meta is None:
            meta = TranscriptionMetadata(transcription_id=record.id)
            db.add(meta)
        meta.translated_text = result.translated_text
        meta.translated_language = result.target_language
        db.commit()

    return result
