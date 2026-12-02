"""Online AI transcript translation service powered by Google Gemini."""

from datetime import datetime, timezone
from typing import Optional

from config import Settings
from schemas.advanced import TranslationResponse
from services.gemini_service import (
    GeminiClientFactory,
    create_gemini_client,
    generate_gemini_text,
)
from services.language_service import resolve_language_metadata


def translate_transcript_text(
    text: str,
    target_language: str,
    source_language: Optional[str],
    settings: Settings,
    transcription_id: Optional[int] = None,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> TranslationResponse:
    """Translate transcript text as an explicit online Google Gemini operation."""
    target_code, target_name = resolve_language_metadata(target_language)
    target_label = target_name or target_language.strip()

    source_code, source_name = resolve_language_metadata(source_language)
    source_hint = f" from {source_name or source_code}" if (source_name or source_code) else ""

    system_instruction = (
        f"You are an accurate multilingual translator. Translate the user's transcript{source_hint} "
        f"into {target_label}. Preserve speaker labels, paragraph breaks, and exact meaning without "
        "adding commentary, explanations, or extra content. Return only the translated text."
    )

    model_used = settings.effective_text_model
    translated_text = generate_gemini_text(
        settings=settings,
        model=model_used,
        system_instruction=system_instruction,
        user_prompt=text,
        temperature=0.2,
        operation="translation",
        client_factory=client_factory,
    )

    return TranslationResponse(
        transcription_id=transcription_id,
        source_language=source_code or source_language,
        target_language=target_code or target_language.strip(),
        target_language_name=target_label,
        translated_text=translated_text,
        model_used=model_used,
        created_at=datetime.now(timezone.utc),
    )
