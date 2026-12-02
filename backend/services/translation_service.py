"""Online AI transcript translation service powered by OpenAI."""

from datetime import datetime, timezone
import logging
from typing import Optional

from fastapi import HTTPException, status
import openai

from config import Settings
from schemas.advanced import TranslationResponse
from services.language_service import resolve_language_metadata
from services.transcription_service import ClientFactory, create_openai_client

logger = logging.getLogger("voicetext_ai.translation")


def execute_openai_chat_completion(
    settings: Settings,
    system_prompt: str,
    user_content: str,
    json_mode: bool = False,
    client_factory: ClientFactory = create_openai_client,
) -> str:
    """Execute an online OpenAI chat completion with centralized error handling."""
    if not settings.openai_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OpenAI API key is not configured on the backend. Online AI services require OPENAI_API_KEY.",
        )

    client = client_factory(settings)
    kwargs = {
        "model": settings.openai_chat_model,
        "temperature": 0.2,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_content},
        ],
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    try:
        completion = client.chat.completions.create(**kwargs)
    except openai.AuthenticationError as exc:
        logger.error("OpenAI authentication failed during chat completion.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream AI provider rejected the configured API credentials.",
        ) from exc
    except openai.RateLimitError as exc:
        logger.warning("OpenAI rate limit reached during chat completion.")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Online AI rate limit reached. Please try again shortly.",
        ) from exc
    except openai.APITimeoutError as exc:
        logger.warning("OpenAI chat request timed out.")
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Online AI request timed out.",
        ) from exc
    except openai.APIConnectionError as exc:
        logger.error("Could not connect to OpenAI API: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to reach the online AI provider.",
        ) from exc
    except openai.APIError as exc:
        logger.error("OpenAI API error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream online AI service error.",
        ) from exc

    choices = getattr(completion, "choices", None) or []
    if not choices:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online AI provider returned an empty response.",
        )
    content = getattr(choices[0].message, "content", "") or ""
    return content.strip()


def translate_transcript_text(
    text: str,
    target_language: str,
    source_language: Optional[str],
    settings: Settings,
    transcription_id: Optional[int] = None,
    client_factory: ClientFactory = create_openai_client,
) -> TranslationResponse:
    """Translate transcript text as an explicit online AI operation."""
    target_code, target_name = resolve_language_metadata(target_language)
    target_label = target_name or target_language.strip()

    source_code, source_name = resolve_language_metadata(source_language)
    source_hint = f" from {source_name or source_code}" if (source_name or source_code) else ""

    system_prompt = (
        f"You are an accurate multilingual translator. Translate the user's transcript{source_hint} "
        f"into {target_label}. Preserve speaker labels, paragraph breaks, and exact meaning without "
        "adding commentary, explanations, or extra content. Return only the translated text."
    )

    translated_text = execute_openai_chat_completion(
        settings=settings,
        system_prompt=system_prompt,
        user_content=text,
        json_mode=False,
        client_factory=client_factory,
    )

    return TranslationResponse(
        transcription_id=transcription_id,
        source_language=source_code or source_language,
        target_language=target_code or target_language.strip(),
        target_language_name=target_label,
        translated_text=translated_text,
        model_used=settings.openai_chat_model,
        created_at=datetime.now(timezone.utc),
    )
