"""Reusable Google Gemini Gen AI client, audio helper, and error mapping service."""

import json
import logging
from pathlib import Path
from typing import Any, Callable, Dict, Optional

from fastapi import HTTPException, status
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
import httpx

from config import Settings

logger = logging.getLogger("voicetext_ai.gemini")

GeminiClientFactory = Callable[[Settings], Any]

GEMINI_API_VERSION = "v1beta"
INLINE_AUDIO_THRESHOLD_BYTES = 18 * 1024 * 1024  # 18 MiB inline limit; larger files use Files API

AUDIO_MIME_BY_EXTENSION: Dict[str, str] = {
    "mp3": "audio/mp3",
    "wav": "audio/wav",
    "m4a": "audio/m4a",
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "webm": "audio/webm",
}


def create_gemini_client(
    settings: Settings,
    *,
    http_client: Optional[httpx.Client] = None,
) -> genai.Client:
    """Instantiate an authenticated Google Gen AI SDK client using the v1beta endpoint."""
    http_options_kwargs: Dict[str, Any] = {
        "api_version": GEMINI_API_VERSION,
        "timeout": int(settings.gemini_timeout_seconds) * 1000,
    }
    if http_client is not None:
        http_options_kwargs["httpx_client"] = http_client

    return genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(**http_options_kwargs),
    )


def ensure_gemini_configured(settings: Settings) -> None:
    """Raise HTTP 503 if GEMINI_API_KEY is missing or left as a placeholder."""
    if not settings.gemini_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Gemini API key is not configured on the backend. "
                "Configure GEMINI_API_KEY in backend/.env to enable online AI processing."
            ),
        )


def resolve_audio_mime_type(extension: str) -> str:
    """Map validated audio extension to a Gemini-compatible MIME type."""
    normalized = (extension or "").strip().lower().lstrip(".")
    mime = AUDIO_MIME_BY_EXTENSION.get(normalized)
    if not mime:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported audio format '.{normalized}' for Gemini audio processing.",
        )
    return mime


def _map_gemini_exception(exc: Exception, operation: str) -> HTTPException:
    """Translate Google Gen AI SDK and transport errors into safe HTTP exceptions."""
    if isinstance(exc, genai_errors.APIError):
        code = int(getattr(exc, "code", 0) or 0)
        message = (getattr(exc, "message", None) or str(exc) or "").strip()
        if code in {401, 403}:
            logger.error("Gemini authentication/permission error during %s (code=%s).", operation, code)
            return HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Upstream Gemini API rejected the configured credentials or permissions.",
            )
        if code == 429:
            logger.warning("Gemini rate limit reached during %s.", operation)
            return HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Online Gemini AI rate limit reached. Please try again shortly.",
            )
        if code == 400:
            logger.warning("Gemini rejected request during %s (code=400).", operation)
            return HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Gemini AI rejected the request: {message or 'invalid input or unsupported media.'}",
            )
        if code in {408, 504}:
            logger.warning("Gemini request timed out during %s (code=%s).", operation, code)
            return HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Online Gemini AI request timed out.",
            )
        logger.error("Gemini API error during %s (code=%s).", operation, code)
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream online Gemini AI service error.",
        )

    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        logger.warning("Gemini transport timeout during %s.", operation)
        return HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Online Gemini AI request timed out.",
        )

    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError, ConnectionError, OSError)):
        logger.error("Unable to reach Gemini API during %s: %s", operation, type(exc).__name__)
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to reach the online Gemini AI provider.",
        )

    logger.error("Unexpected Gemini error during %s: %s", operation, type(exc).__name__)
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="Upstream online Gemini AI service error.",
    )


def _extract_response_text(response: Any) -> str:
    """Safely extract text output from a Gemini GenerateContentResponse."""
    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()

    candidates = getattr(response, "candidates", None) or []
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        collected = [getattr(p, "text", "") for p in parts if isinstance(getattr(p, "text", None), str)]
        joined = "".join(collected).strip()
        if joined:
            return joined
    return ""


def _parse_json_payload(raw_text: str, operation: str) -> Dict[str, Any]:
    """Parse JSON returned by Gemini, stripping accidental markdown code fences if present."""
    cleaned = (raw_text or "").strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        logger.warning("Gemini returned non-JSON payload for %s: %s", operation, exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online Gemini AI returned an invalid structured response.",
        ) from exc

    if not isinstance(parsed, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online Gemini AI returned an unexpected response structure.",
        )
    return parsed


def generate_gemini_text(
    *,
    settings: Settings,
    model: str,
    system_instruction: str,
    user_prompt: str,
    temperature: float = 0.2,
    operation: str = "text_generation",
    client_factory: GeminiClientFactory = create_gemini_client,
) -> str:
    """Run a text-only Gemini generate_content call with unified error handling."""
    ensure_gemini_configured(settings)
    client = client_factory(settings)
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=temperature,
    )
    try:
        response = client.models.generate_content(
            model=model,
            contents=user_prompt,
            config=config,
        )
    except Exception as exc:
        raise _map_gemini_exception(exc, operation) from exc

    text = _extract_response_text(response)
    if not text:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online Gemini AI provider returned an empty response.",
        )
    return text


def generate_gemini_json(
    *,
    settings: Settings,
    model: str,
    system_instruction: str,
    user_prompt: str,
    response_schema: Optional[Any] = None,
    temperature: float = 0.1,
    operation: str = "structured_generation",
    client_factory: GeminiClientFactory = create_gemini_client,
) -> Dict[str, Any]:
    """Run a JSON-mode Gemini generate_content call and return a parsed dict."""
    ensure_gemini_configured(settings)
    client = client_factory(settings)
    config_kwargs: Dict[str, Any] = {
        "system_instruction": system_instruction,
        "temperature": temperature,
        "response_mime_type": "application/json",
    }
    if response_schema is not None:
        config_kwargs["response_schema"] = response_schema

    try:
        response = client.models.generate_content(
            model=model,
            contents=user_prompt,
            config=types.GenerateContentConfig(**config_kwargs),
        )
    except Exception as exc:
        raise _map_gemini_exception(exc, operation) from exc

    raw_text = _extract_response_text(response)
    return _parse_json_payload(raw_text, operation)


def generate_gemini_audio_json(
    *,
    settings: Settings,
    model: str,
    audio_path: Path,
    mime_type: str,
    file_size_bytes: int,
    system_instruction: str,
    prompt_text: str,
    response_schema: Optional[Any] = None,
    operation: str = "audio_transcription",
    client_factory: GeminiClientFactory = create_gemini_client,
) -> tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """
    Transcribe/analyze an audio file with Gemini using inline bytes or the Gemini Files API.

    Files uploaded to the Gemini Files API are automatically deleted in a finally block.
    Returns (parsed_json_dict, usage_metadata_dict_or_none).
    """
    ensure_gemini_configured(settings)
    client = client_factory(settings)

    config_kwargs: Dict[str, Any] = {
        "system_instruction": system_instruction,
        "temperature": 0.1,
        "response_mime_type": "application/json",
    }
    if response_schema is not None:
        config_kwargs["response_schema"] = response_schema
    config = types.GenerateContentConfig(**config_kwargs)

    uploaded_file: Any = None
    try:
        if file_size_bytes <= INLINE_AUDIO_THRESHOLD_BYTES:
            audio_bytes = audio_path.read_bytes()
            audio_part: Any = types.Part.from_bytes(data=audio_bytes, mime_type=mime_type)
        else:
            uploaded_file = client.files.upload(
                file=str(audio_path),
                config={"mime_type": mime_type},
            )
            audio_part = uploaded_file

        response = client.models.generate_content(
            model=model,
            contents=[prompt_text, audio_part],
            config=config,
        )
    except Exception as exc:
        raise _map_gemini_exception(exc, operation) from exc
    finally:
        if uploaded_file is not None:
            remote_name = getattr(uploaded_file, "name", None)
            if remote_name:
                try:
                    client.files.delete(name=remote_name)
                except Exception as cleanup_exc:
                    logger.warning("Failed to delete temporary Gemini remote file: %s", type(cleanup_exc).__name__)

    raw_text = _extract_response_text(response)
    parsed = _parse_json_payload(raw_text, operation)

    usage_meta = getattr(response, "usage_metadata", None)
    usage_dict: Optional[Dict[str, Any]] = None
    if usage_meta is not None:
        if isinstance(usage_meta, dict):
            usage_dict = usage_meta
        else:
            model_dump = getattr(usage_meta, "model_dump", None)
            if callable(model_dump):
                usage_dict = model_dump(exclude_none=True)

    return parsed, usage_dict
