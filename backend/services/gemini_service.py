"""Reusable Google Gemini Gen AI client, audio helper, retry policy, and error mapping service."""

from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
import random
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import uuid

from fastapi import HTTPException, status
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
import httpx

from config import Settings

logger = logging.getLogger("voicetext_ai.gemini")

GeminiClientFactory = Callable[[Settings], Any]

DEFAULT_GEMINI_API_VERSION = "v1beta"
INLINE_AUDIO_THRESHOLD_BYTES = 18 * 1024 * 1024  # 18 MiB inline limit; larger files use Files API
FILE_PROCESSING_MAX_POLLS = 10
FILE_PROCESSING_POLL_INTERVAL_SECONDS = 1.0

_correlation_id_ctx: ContextVar[str] = ContextVar("voicetext_correlation_id", default="")

AUDIO_MIME_BY_EXTENSION: Dict[str, str] = {
    "mp3": "audio/mp3",
    "wav": "audio/wav",
    "m4a": "audio/m4a",
    "mp4": "audio/mp4",
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "webm": "audio/webm",
}


@dataclass
class ExtractedAudioResult:
    """Normalized output extracted from a Gemini audio transcription response."""

    text: str
    language_code: Optional[str] = None
    segments: List[Dict[str, Any]] = field(default_factory=list)
    usage: Optional[Dict[str, Any]] = None
    diarization_fallback_used: bool = False


def set_correlation_id(correlation_id: str) -> Any:
    """Bind a request correlation ID to the active context and return the reset token."""
    return _correlation_id_ctx.set(correlation_id)


def reset_correlation_id(token: Any) -> None:
    """Reset the correlation ID context variable."""
    _correlation_id_ctx.reset(token)


def get_correlation_id() -> str:
    """Return active request correlation ID or generate a short ID for service calls."""
    existing = _correlation_id_ctx.get()
    return existing or uuid.uuid4().hex[:12]


def _resolve_api_version(settings: Any) -> str:
    """Resolve Gemini REST API version safely from Settings, defaulting to v1beta."""
    effective = getattr(settings, "effective_api_version", None)
    if isinstance(effective, str) and effective.strip():
        return effective.strip().lower()
    raw = getattr(settings, "gemini_api_version", None)
    if isinstance(raw, str) and raw.strip():
        cleaned = raw.strip().strip('"').strip("'").lower()
        if cleaned in {"v1beta", "v1"}:
            return cleaned
    return DEFAULT_GEMINI_API_VERSION


def create_gemini_client(
    settings: Settings,
    *,
    http_client: Optional[httpx.Client] = None,
) -> genai.Client:
    """Instantiate an authenticated Google Gen AI SDK client using configured API version."""
    http_options_kwargs: Dict[str, Any] = {
        "api_version": _resolve_api_version(settings),
        "timeout": int(getattr(settings, "gemini_timeout_seconds", 120)) * 1000,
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
                "Configure GEMINI_API_KEY in Render or backend/.env to enable online AI processing."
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


def _is_retryable_exception(exc: Exception) -> bool:
    """Return True only for transient rate-limit, server, or transport failures."""
    if isinstance(exc, genai_errors.APIError):
        code = int(getattr(exc, "code", 0) or 0)
        return code in {429, 500, 502, 503, 504}
    return isinstance(
        exc,
        (httpx.TimeoutException, TimeoutError, httpx.ConnectError, httpx.NetworkError, ConnectionError),
    )


def map_gemini_exception(
    exc: Exception,
    operation: str,
    *,
    model: Optional[str] = None,
    api_version: str = DEFAULT_GEMINI_API_VERSION,
    correlation_id: Optional[str] = None,
) -> HTTPException:
    """Translate Google Gen AI SDK and transport errors into safe, actionable HTTP exceptions."""
    cid = correlation_id or get_correlation_id()
    model_label = model or "unknown"

    if isinstance(exc, HTTPException):
        return exc

    if isinstance(exc, genai_errors.APIError):
        code = int(getattr(exc, "code", 0) or 0)
        raw_message = (getattr(exc, "message", None) or "").strip()
        lower_msg = raw_message.lower()

        if code in {401, 403} or "api_key_invalid" in lower_msg or "api key not valid" in lower_msg:
            logger.error(
                "Gemini auth error | cid=%s | op=%s | model=%s | code=%s",
                cid,
                operation,
                model_label,
                code,
            )
            return HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Upstream Gemini API rejected the configured API key or permissions.",
            )

        if code == 404 or "not_found" in lower_msg or "is not found for api version" in lower_msg:
            logger.error(
                "Gemini model/endpoint not found | cid=%s | op=%s | model=%s | api=%s | code=%s",
                cid,
                operation,
                model_label,
                api_version,
                code,
            )
            return HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Configured Gemini model '{model_label}' is unavailable on API version {api_version}.",
            )

        if code == 429:
            logger.warning(
                "Gemini rate/quota limit | cid=%s | op=%s | model=%s",
                cid,
                operation,
                model_label,
            )
            if "quota" in lower_msg and "exceeded your current quota" in lower_msg:
                return HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Online Gemini API quota has been exhausted. Please check billing or try later.",
                )
            return HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Online Gemini AI rate limit reached. Please try again shortly.",
            )

        if code == 400:
            logger.warning(
                "Gemini 400 validation failure | cid=%s | op=%s | model=%s | kind=%s",
                cid,
                operation,
                model_label,
                "developer_instruction" if "developer instruction" in lower_msg else "invalid_argument",
            )
            if "developer instruction" in lower_msg or "system instruction" in lower_msg:
                return HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Gemini model '{model_label}' does not support system/developer instructions for this operation.",
                )
            if "response_mime_type" in lower_msg or "response_schema" in lower_msg or "json mode" in lower_msg:
                return HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Gemini model '{model_label}' does not support structured JSON output for this operation.",
                )
            if "api key" in lower_msg:
                return HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Upstream Gemini API rejected the configured API key.",
                )
            return HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Gemini AI rejected the audio or request input. Please check the file format and try again.",
            )

        if code in {408, 504}:
            logger.warning("Gemini timeout | cid=%s | op=%s | model=%s | code=%s", cid, operation, model_label, code)
            return HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Online Gemini AI request timed out. Please try again with a shorter clip.",
            )

        if code == 503:
            logger.warning(
                "Gemini 503 service unavailable | cid=%s | op=%s | model=%s",
                cid,
                operation,
                model_label,
            )
            return HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Online Gemini AI service is temporarily unavailable (503). Please try again shortly.",
            )

        logger.error("Gemini upstream API error | cid=%s | op=%s | model=%s | code=%s", cid, operation, model_label, code)
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online Gemini AI service is temporarily unavailable. Please try again shortly.",
        )

    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        logger.warning("Gemini transport timeout | cid=%s | op=%s | model=%s", cid, operation, model_label)
        return HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Online Gemini AI request timed out. Please try again shortly.",
        )

    if isinstance(exc, (httpx.ConnectError, httpx.NetworkError, ConnectionError, OSError)):
        logger.error(
            "Gemini network failure | cid=%s | op=%s | model=%s | type=%s",
            cid,
            operation,
            model_label,
            type(exc).__name__,
        )
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to reach the online Gemini AI provider due to a network error.",
        )

    logger.error(
        "Unexpected Gemini error | cid=%s | op=%s | model=%s | type=%s",
        cid,
        operation,
        model_label,
        type(exc).__name__,
    )
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail="Upstream online Gemini AI service error.",
    )


def _extract_retry_delay_seconds(exc: Exception) -> Optional[float]:
    """Extract optional server-suggested retry delay from HTTP 429 APIError responses."""
    raw = str(exc) or ""
    # Look for e.g. 'retryDelay': '2s' or Retry-After header
    response = getattr(exc, "response", None)
    if response is not None:
        headers = getattr(response, "headers", None)
        if headers:
            retry_after = headers.get("retry-after") or headers.get("Retry-After")
            if retry_after:
                try:
                    return max(0.2, min(5.0, float(str(retry_after).strip())))
                except ValueError:
                    pass
    if "retryDelay" in raw:
        import re as _re

        match = _re.search(r"retryDelay['\"]?\s*[:=]\s*['\"]?(\d+(?:\.\d+)?)s", raw)
        if match:
            try:
                return max(0.2, min(5.0, float(match.group(1))))
            except ValueError:
                pass
    return None


def _call_with_retry(
    fn: Callable[[], Any],
    *,
    settings: Settings,
    operation: str,
    model: str,
    correlation_id: str,
) -> Any:
    """Invoke a Gemini SDK call with bounded exponential backoff on retryable errors only."""
    max_retries = max(0, int(getattr(settings, "gemini_max_retries", 2)))
    base_delay = max(0.0, float(getattr(settings, "gemini_retry_backoff_seconds", 0.5)))

    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            if attempt < max_retries and _is_retryable_exception(exc):
                hint_delay = _extract_retry_delay_seconds(exc) if base_delay > 0 else None
                if hint_delay is not None:
                    delay = hint_delay
                elif base_delay > 0:
                    exp_delay = min(6.0, base_delay * (2 ** attempt))
                    delay = round(exp_delay * random.uniform(0.75, 1.25), 3)
                else:
                    delay = 0.0
                logger.warning(
                    "Retrying Gemini call | cid=%s | op=%s | model=%s | attempt=%d/%d | delay=%.2fs | err=%s",
                    correlation_id,
                    operation,
                    model,
                    attempt + 1,
                    max_retries + 1,
                    delay,
                    type(exc).__name__,
                )
                if delay > 0:
                    time.sleep(delay)
                continue
            raise map_gemini_exception(
                exc,
                operation,
                model=model,
                api_version=_resolve_api_version(settings),
                correlation_id=correlation_id,
            ) from exc


def _parse_offset_seconds(raw_offset: Any) -> Optional[float]:
    """Convert protobuf Duration strings like '1.25s' or numbers into float seconds."""
    if raw_offset is None:
        return None
    if isinstance(raw_offset, (int, float)):
        return round(float(raw_offset), 3)
    if isinstance(raw_offset, str):
        cleaned = raw_offset.strip().rstrip("s")
        try:
            return round(float(cleaned), 3)
        except ValueError:
            return None
    return None


def _extract_usage_metadata(response: Any) -> Optional[Dict[str, Any]]:
    """Safely convert Gemini response usage_metadata into a plain dictionary."""
    usage_meta = getattr(response, "usage_metadata", None)
    if usage_meta is None:
        return None
    if isinstance(usage_meta, dict):
        return usage_meta
    model_dump = getattr(usage_meta, "model_dump", None)
    if callable(model_dump):
        return model_dump(exclude_none=True)
    return None


def _extract_response_text(response: Any) -> str:
    """Safely extract text output from standard or specialized transcription response parts."""
    text = getattr(response, "text", None)
    if isinstance(text, str) and text.strip():
        return text.strip()

    collected: List[str] = []
    candidates = getattr(response, "candidates", None) or []
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            part_text = getattr(part, "text", None)
            if isinstance(part_text, str) and part_text.strip():
                collected.append(part_text.strip())
                continue
            audio_tx = getattr(part, "audio_transcription", None)
            if audio_tx is not None:
                tx_text = (
                    audio_tx.get("text")
                    if isinstance(audio_tx, dict)
                    else getattr(audio_tx, "text", None)
                )
                if isinstance(tx_text, str) and tx_text.strip():
                    collected.append(tx_text.strip())
    return " ".join(collected).strip()


def extract_transcription_output(response: Any) -> ExtractedAudioResult:
    """Extract text, optional native audio_transcription segments/language, and usage metadata."""
    text_parts: List[str] = []
    segments: List[Dict[str, Any]] = []
    detected_lang: Optional[str] = None

    candidates = getattr(response, "candidates", None) or []
    for candidate in candidates:
        content = getattr(candidate, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            audio_tx = getattr(part, "audio_transcription", None)
            if audio_tx is not None:
                get_field = (
                    (lambda obj, k: obj.get(k))
                    if isinstance(audio_tx, dict)
                    else (lambda obj, k: getattr(obj, k, None))
                )
                tx_text = get_field(audio_tx, "text")
                tx_lang = get_field(audio_tx, "language_code")
                tx_speaker = get_field(audio_tx, "speaker_label")
                tx_start = _parse_offset_seconds(get_field(audio_tx, "start_offset"))
                tx_end = _parse_offset_seconds(get_field(audio_tx, "end_offset"))
                raw_words = get_field(audio_tx, "words") or []

                seg_words: List[Dict[str, Any]] = []
                for w in raw_words:
                    w_get = (lambda o, k: o.get(k)) if isinstance(w, dict) else (lambda o, k: getattr(o, k, None))
                    w_text = w_get(w, "word")
                    w_start = _parse_offset_seconds(w_get(w, "start_offset"))
                    w_end = _parse_offset_seconds(w_get(w, "end_offset"))
                    if w_text:
                        seg_words.append({"word": str(w_text), "start": w_start, "end": w_end})

                if tx_start is None and seg_words:
                    tx_start = seg_words[0]["start"]
                if tx_end is None and seg_words:
                    tx_end = seg_words[-1]["end"]

                seg_lang: Optional[str] = None
                if isinstance(tx_lang, str) and tx_lang.strip():
                    seg_lang = tx_lang.strip().split("-")[0].lower()
                    if not detected_lang:
                        detected_lang = seg_lang

                if isinstance(tx_text, str) and tx_text.strip():
                    cleaned_tx = tx_text.strip()
                    text_parts.append(cleaned_tx)
                    segments.append(
                        {
                            "start": tx_start,
                            "end": tx_end,
                            "speaker": str(tx_speaker).strip() if tx_speaker else None,
                            "language_code": seg_lang,
                            "text": cleaned_tx,
                            "words": seg_words,
                        }
                    )
                continue

            part_text = getattr(part, "text", None)
            if isinstance(part_text, str) and part_text.strip():
                text_parts.append(part_text.strip())

    combined_text = "\n".join(text_parts).strip()
    if not combined_text:
        raw_top_text = getattr(response, "text", None)
        if isinstance(raw_top_text, str):
            combined_text = raw_top_text.strip()

    return ExtractedAudioResult(
        text=combined_text,
        language_code=detected_lang,
        segments=segments,
        usage=_extract_usage_metadata(response),
    )


def _validate_gemini_response(
    response: Any,
    *,
    operation: str,
    model: str,
    correlation_id: str,
) -> None:
    """Validate response object, block feedback, candidates, and finish_reason safely."""
    if response is None:
        logger.error("Gemini returned None response | cid=%s | op=%s | model=%s", correlation_id, operation, model)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online Gemini AI returned an empty response object.",
        )

    prompt_feedback = getattr(response, "prompt_feedback", None)
    block_reason = getattr(prompt_feedback, "block_reason", None) if prompt_feedback else None
    if block_reason:
        logger.warning(
            "Gemini prompt blocked | cid=%s | op=%s | model=%s | reason=%s",
            correlation_id,
            operation,
            model,
            block_reason,
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Gemini blocked this request ({block_reason}). Please verify the audio content.",
        )

    candidates = getattr(response, "candidates", None)
    top_text = getattr(response, "text", None)
    if candidates is not None and len(candidates) == 0 and not (isinstance(top_text, str) and top_text.strip()):
        logger.warning(
            "Gemini returned zero candidates | cid=%s | op=%s | model=%s",
            correlation_id,
            operation,
            model,
        )
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Gemini returned zero candidates for this audio recording.",
        )

    finish_reason = None
    part_count = 0
    tx_part_count = 0
    if candidates:
        first = candidates[0]
        finish_reason = getattr(first, "finish_reason", None)
        content = getattr(first, "content", None)
        parts = getattr(content, "parts", None) or []
        part_count = len(parts)
        tx_part_count = sum(1 for p in parts if getattr(p, "audio_transcription", None) is not None)
        reason_str = str(finish_reason or "").upper()
        if part_count == 0 and any(
            bad in reason_str for bad in ("SAFETY", "RECITATION", "PROHIBITED", "BLOCKLIST", "SPII", "MALFORMED")
        ):
            logger.warning(
                "Gemini candidate blocked | cid=%s | op=%s | model=%s | finish_reason=%s",
                correlation_id,
                operation,
                model,
                finish_reason,
            )
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Gemini could not transcribe this audio (finish_reason={finish_reason}).",
            )

    logger.info(
        "Gemini response diagnostics | cid=%s | op=%s | model=%s | candidates=%s | parts=%d | tx_parts=%d | finish=%s",
        correlation_id,
        operation,
        model,
        len(candidates) if candidates is not None else "n/a",
        part_count,
        tx_part_count,
        finish_reason or "unknown",
    )


def _parse_json_payload(raw_text: str, operation: str, correlation_id: str) -> Dict[str, Any]:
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
        logger.warning(
            "Gemini returned non-JSON payload | cid=%s | op=%s | err=%s",
            correlation_id,
            operation,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online Gemini AI returned an unexpected response format.",
        ) from exc

    if not isinstance(parsed, dict):
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online Gemini AI returned an unexpected response structure.",
        )
    return parsed


def _wait_for_uploaded_file_active(
    client: Any,
    uploaded_file: Any,
    *,
    correlation_id: str,
) -> None:
    """Poll Gemini Files API briefly if an uploaded file starts in PROCESSING state."""
    remote_name = getattr(uploaded_file, "name", None)
    files_api = getattr(client, "files", None)
    get_fn = getattr(files_api, "get", None)
    if not remote_name or not callable(get_fn):
        return

    current = uploaded_file
    for _ in range(FILE_PROCESSING_MAX_POLLS):
        state_obj = getattr(current, "state", None)
        state_name = str(getattr(state_obj, "name", state_obj) or "").upper()
        if state_name in {"", "ACTIVE", "STATE_UNSPECIFIED"}:
            return
        if "FAILED" in state_name:
            logger.error("Gemini Files API rejected uploaded file | cid=%s | state=%s", correlation_id, state_name)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Gemini could not process the uploaded audio file format.",
            )
        time.sleep(FILE_PROCESSING_POLL_INTERVAL_SECONDS)
        current = get_fn(name=remote_name)


def _prepare_audio_part(
    *,
    client: Any,
    audio_path: Path,
    mime_type: str,
    file_size_bytes: int,
    settings: Settings,
    model: str,
    operation: str,
    correlation_id: str,
) -> Tuple[Any, Optional[Any]]:
    """Build inline Part or upload large audio via Files API with active-state verification."""
    if file_size_bytes <= INLINE_AUDIO_THRESHOLD_BYTES:
        audio_bytes = audio_path.read_bytes()
        return types.Part.from_bytes(data=audio_bytes, mime_type=mime_type), None

    uploaded_file = _call_with_retry(
        lambda: client.files.upload(file=str(audio_path), config={"mime_type": mime_type}),
        settings=settings,
        operation=f"{operation}.file_upload",
        model=model,
        correlation_id=correlation_id,
    )
    _wait_for_uploaded_file_active(client, uploaded_file, correlation_id=correlation_id)
    return uploaded_file, uploaded_file


def _cleanup_remote_file(client: Any, uploaded_file: Any, correlation_id: str) -> None:
    """Best-effort deletion of remote Gemini Files API upload."""
    if uploaded_file is None:
        return
    remote_name = getattr(uploaded_file, "name", None)
    if not remote_name:
        return
    try:
        client.files.delete(name=remote_name)
    except Exception as cleanup_exc:
        logger.warning(
            "Failed to delete temporary Gemini remote file | cid=%s | err=%s",
            correlation_id,
            type(cleanup_exc).__name__,
        )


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
    """Run a text-only Gemini generate_content call with retry and unified error mapping."""
    ensure_gemini_configured(settings)
    cid = get_correlation_id()
    client = client_factory(settings)
    config = types.GenerateContentConfig(
        system_instruction=system_instruction,
        temperature=temperature,
    )

    response = _call_with_retry(
        lambda: client.models.generate_content(model=model, contents=user_prompt, config=config),
        settings=settings,
        operation=operation,
        model=model,
        correlation_id=cid,
    )
    _validate_gemini_response(response, operation=operation, model=model, correlation_id=cid)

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
    """Run a JSON-mode Gemini generate_content call for compatible text models and return dict."""
    ensure_gemini_configured(settings)
    cid = get_correlation_id()
    client = client_factory(settings)
    config_kwargs: Dict[str, Any] = {
        "system_instruction": system_instruction,
        "temperature": temperature,
        "response_mime_type": "application/json",
    }
    if response_schema is not None:
        config_kwargs["response_schema"] = response_schema
    config = types.GenerateContentConfig(**config_kwargs)

    response = _call_with_retry(
        lambda: client.models.generate_content(model=model, contents=user_prompt, config=config),
        settings=settings,
        operation=operation,
        model=model,
        correlation_id=cid,
    )
    _validate_gemini_response(response, operation=operation, model=model, correlation_id=cid)

    raw_text = _extract_response_text(response)
    return _parse_json_payload(raw_text, operation, cid)


def generate_gemini_audio_transcription(
    *,
    settings: Settings,
    model: str,
    audio_path: Path,
    mime_type: str,
    file_size_bytes: int,
    user_prompt: Optional[str] = None,
    operation: str = "audio_transcription",
    client_factory: GeminiClientFactory = create_gemini_client,
) -> ExtractedAudioResult:
    """
    Transcribe audio with a dedicated transcription model (e.g. gemini-3.5-transcribe).

    Never sends system/developer instructions or JSON schema configuration. Sends user-content
    instructions alongside audio and automatically falls back to audio-only contents if the
    transcription model rejects mixed text+audio input with HTTP 400 INVALID_ARGUMENT.
    """
    ensure_gemini_configured(settings)
    cid = get_correlation_id()
    client = client_factory(settings)

    uploaded_file: Any = None
    try:
        audio_part, uploaded_file = _prepare_audio_part(
            client=client,
            audio_path=audio_path,
            mime_type=mime_type,
            file_size_bytes=file_size_bytes,
            settings=settings,
            model=model,
            operation=operation,
            correlation_id=cid,
        )

        contents: List[Any] = [user_prompt, audio_part] if user_prompt else [audio_part]
        try:
            response = _call_with_retry(
                lambda: client.models.generate_content(model=model, contents=contents),
                settings=settings,
                operation=operation,
                model=model,
                correlation_id=cid,
            )
        except HTTPException as exc:
            # Dedicated transcription models may reject auxiliary text parts inside contents.
            # Retry once with pure audio contents before surfacing the 400 error.
            if user_prompt and exc.status_code == status.HTTP_400_BAD_REQUEST:
                logger.info(
                    "Retrying audio transcription with audio-only contents | cid=%s | model=%s",
                    cid,
                    model,
                )
                response = _call_with_retry(
                    lambda: client.models.generate_content(model=model, contents=[audio_part]),
                    settings=settings,
                    operation=f"{operation}.audio_only_fallback",
                    model=model,
                    correlation_id=cid,
                )
            else:
                raise
    finally:
        _cleanup_remote_file(client, uploaded_file, cid)

    _validate_gemini_response(response, operation=operation, model=model, correlation_id=cid)
    extracted = extract_transcription_output(response)
    if not extracted.text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No speech could be transcribed from this audio recording (empty transcription).",
        )
    return extracted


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
    operation: str = "audio_transcription_json",
    client_factory: GeminiClientFactory = create_gemini_client,
) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
    """
    Run structured audio analysis/transcription for multimodal Flash models (e.g. gemini-3.8-flash)
    that natively support system_instruction and JSON response schemas.
    """
    ensure_gemini_configured(settings)
    cid = get_correlation_id()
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
        audio_part, uploaded_file = _prepare_audio_part(
            client=client,
            audio_path=audio_path,
            mime_type=mime_type,
            file_size_bytes=file_size_bytes,
            settings=settings,
            model=model,
            operation=operation,
            correlation_id=cid,
        )
        response = _call_with_retry(
            lambda: client.models.generate_content(
                model=model,
                contents=[prompt_text, audio_part],
                config=config,
            ),
            settings=settings,
            operation=operation,
            model=model,
            correlation_id=cid,
        )
    finally:
        _cleanup_remote_file(client, uploaded_file, cid)

    raw_text = _extract_response_text(response)
    parsed = _parse_json_payload(raw_text, operation, cid)
    return parsed, _extract_usage_metadata(response)


def generate_gemini_diarized_audio(
    *,
    settings: Settings,
    model: str,
    audio_path: Path,
    mime_type: str,
    file_size_bytes: int,
    language_hint: Optional[str] = None,
    operation: str = "multilingual_diarized_transcription",
    client_factory: GeminiClientFactory = create_gemini_client,
) -> ExtractedAudioResult:
    """
    Transcribe pre-recorded multi-speaker audio with VERBATIM diarization & word timestamps.

    Strictly uses AudioTranscriptionConfigMode.VERBATIM (never SMART, never custom_vocabulary,
    never developer/system_instruction, never response_mime_type JSON on gemini-3.5-transcribe).
    """
    ensure_gemini_configured(settings)
    cid = get_correlation_id()
    client = client_factory(settings)

    at_kwargs: Dict[str, Any] = {
        "mode": types.AudioTranscriptionConfigMode.VERBATIM,
        "diarization": True,
        "word_timestamp": True,
    }
    cleaned_lang = (language_hint or "").strip().lower()
    if cleaned_lang and cleaned_lang != "auto":
        at_kwargs["language_codes"] = [cleaned_lang]

    config = types.GenerateContentConfig(
        audio_transcription_config=types.AudioTranscriptionConfig(**at_kwargs),
    )

    uploaded_file: Any = None
    fallback_used = False
    try:
        audio_part, uploaded_file = _prepare_audio_part(
            client=client,
            audio_path=audio_path,
            mime_type=mime_type,
            file_size_bytes=file_size_bytes,
            settings=settings,
            model=model,
            operation=operation,
            correlation_id=cid,
        )

        try:
            response = _call_with_retry(
                lambda: client.models.generate_content(
                    model=model,
                    contents=[audio_part],
                    config=config,
                ),
                settings=settings,
                operation=operation,
                model=model,
                correlation_id=cid,
            )
        except HTTPException as exc:
            logger.error(
                "Gemini diarized transcription failed | cid=%s | model=%s | status=%s",
                cid,
                model,
                exc.status_code,
            )
            raise
    finally:
        _cleanup_remote_file(client, uploaded_file, cid)

    _validate_gemini_response(response, operation=operation, model=model, correlation_id=cid)
    extracted = extract_transcription_output(response)
    extracted.diarization_fallback_used = fallback_used
    if not extracted.text and not extracted.segments:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="No speech could be transcribed from this audio recording (empty transcription).",
        )
    return extracted
