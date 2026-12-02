"""Online-only OpenAI Audio Transcription service."""

from datetime import datetime, timezone
import logging
import math
from typing import Any, Callable, Dict, List, Optional

from fastapi import HTTPException, status
import openai
from openai import OpenAI

from config import Settings
from schemas.transcription import TranscriptSegment, TranscriptionResponse
from services.audio_service import StagedAudioFile
from services.language_service import LANGUAGE_DISCLAIMER, resolve_language_metadata

logger = logging.getLogger("voicetext_ai.transcription")

SUPPORTED_TRANSCRIPTION_MODELS: Dict[str, Dict[str, Any]] = {
    "gpt-transcribe": {
        "response_format": "json",
        "supports_prompt": True,
        "supports_logprobs": False,
        "supports_diarization": False,
        "supports_timestamps": False,
    },
    "gpt-4o-transcribe": {
        "response_format": "json",
        "supports_prompt": True,
        "supports_logprobs": True,
        "supports_diarization": False,
        "supports_timestamps": False,
    },
    "gpt-4o-mini-transcribe": {
        "response_format": "json",
        "supports_prompt": True,
        "supports_logprobs": True,
        "supports_diarization": False,
        "supports_timestamps": False,
    },
    "whisper-1": {
        "response_format": "verbose_json",
        "supports_prompt": True,
        "supports_logprobs": False,
        "supports_diarization": False,
        "supports_timestamps": True,
    },
    "gpt-4o-transcribe-diarize": {
        "response_format": "diarized_json",
        "supports_prompt": False,
        "supports_logprobs": False,
        "supports_diarization": True,
        "supports_timestamps": True,
    },
}

ClientFactory = Callable[[Settings], OpenAI]


def create_openai_client(settings: Settings) -> OpenAI:
    """Instantiate an authenticated OpenAI client using backend-only settings."""
    return OpenAI(
        api_key=settings.openai_api_key,
        timeout=float(settings.openai_timeout_seconds),
    )


def _select_model(requested_model: Optional[str], settings: Settings) -> str:
    """Validate and select an online OpenAI transcription model."""
    selected = (requested_model or settings.openai_transcription_model).strip()
    if selected not in SUPPORTED_TRANSCRIPTION_MODELS:
        allowed = ", ".join(SUPPORTED_TRANSCRIPTION_MODELS.keys())
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported transcription model '{selected}'. Supported online models: {allowed}.",
        )
    return selected


def _build_api_kwargs(
    model: str,
    file_obj: Any,
    explicit_iso_lang: Optional[str],
    prompt: Optional[str],
) -> Dict[str, Any]:
    """Build model-specific OpenAI audio.transcriptions.create arguments."""
    caps = SUPPORTED_TRANSCRIPTION_MODELS[model]
    kwargs: Dict[str, Any] = {
        "file": file_obj,
        "model": model,
        "response_format": caps["response_format"],
    }
    if explicit_iso_lang:
        kwargs["language"] = explicit_iso_lang
    if caps["supports_logprobs"]:
        kwargs["include"] = ["logprobs"]
    if caps["supports_diarization"]:
        kwargs["chunking_strategy"] = "auto"
    if model == "whisper-1":
        kwargs["timestamp_granularities"] = ["segment"]
    if prompt and prompt.strip() and caps["supports_prompt"]:
        kwargs["prompt"] = prompt.strip()
    return kwargs


def _compute_confidence_from_logprobs(logprobs: Optional[List[Any]]) -> Optional[float]:
    """Derive average token probability (0.0-1.0) from model logprobs when available."""
    if not logprobs:
        return None
    probs: List[float] = []
    for entry in logprobs:
        lp = getattr(entry, "logprob", None) if not isinstance(entry, dict) else entry.get("logprob")
        if isinstance(lp, (int, float)):
            probs.append(min(1.0, max(0.0, math.exp(lp))))
    if not probs:
        return None
    return round(sum(probs) / len(probs), 4)


def _extract_detected_language(
    response: Any,
    explicit_iso_lang: Optional[str],
) -> tuple[Optional[str], Optional[str], str]:
    """Extract canonical ISO code, display name, and language source."""
    if explicit_iso_lang:
        code, name = resolve_language_metadata(explicit_iso_lang)
        return code, name, "user-selected"

    # gpt-transcribe returns languages=[TranscriptionLanguage(code=...)]
    languages_attr = getattr(response, "languages", None)
    if languages_attr and len(languages_attr) > 0:
        first = languages_attr[0]
        raw_code = getattr(first, "code", None) if not isinstance(first, dict) else first.get("code")
        code, name = resolve_language_metadata(raw_code)
        if code:
            return code, name, "auto-detected"

    # whisper-1 verbose_json returns language="english" / "telugu" / "hindi"
    single_lang = getattr(response, "language", None)
    if isinstance(single_lang, str) and single_lang.strip():
        code, name = resolve_language_metadata(single_lang)
        if code:
            return code, name, "auto-detected"

    return None, None, "auto-detected"


def _extract_segments(response: Any) -> List[TranscriptSegment]:
    """Extract segment timestamps and optional speaker labels when returned."""
    raw_segments = getattr(response, "segments", None)
    if not raw_segments:
        return []

    segments: List[TranscriptSegment] = []
    for seg in raw_segments:
        if isinstance(seg, dict):
            seg_id = seg.get("id")
            start = seg.get("start")
            end = seg.get("end")
            text = (seg.get("text") or "").strip()
            speaker = seg.get("speaker")
        else:
            seg_id = getattr(seg, "id", None)
            start = getattr(seg, "start", None)
            end = getattr(seg, "end", None)
            text = (getattr(seg, "text", "") or "").strip()
            speaker = getattr(seg, "speaker", None)

        segments.append(
            TranscriptSegment(
                id=seg_id,
                start=float(start) if isinstance(start, (int, float)) else None,
                end=float(end) if isinstance(end, (int, float)) else None,
                text=text,
                speaker=speaker,
            )
        )
    return segments


def _extract_duration(response: Any, staged_audio: StagedAudioFile) -> Optional[float]:
    """Determine audio duration in seconds from model output or WAV header."""
    resp_duration = getattr(response, "duration", None)
    if isinstance(resp_duration, (int, float)):
        return round(float(resp_duration), 2)

    usage = getattr(response, "usage", None)
    usage_seconds = getattr(usage, "seconds", None) if usage is not None else None
    if isinstance(usage_seconds, (int, float)):
        return round(float(usage_seconds), 2)

    return staged_audio.duration_seconds


def _extract_usage(response: Any) -> Optional[Dict[str, Any]]:
    """Serialize OpenAI usage metadata safely if present."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return None
    if isinstance(usage, dict):
        return usage
    model_dump = getattr(usage, "model_dump", None)
    if callable(model_dump):
        return model_dump()
    return None


def transcribe_audio_file(
    staged_audio: StagedAudioFile,
    settings: Settings,
    language: Optional[str] = None,
    model: Optional[str] = None,
    prompt: Optional[str] = None,
    transcription_mode: str = "online_batch",
    client_factory: ClientFactory = create_openai_client,
) -> TranscriptionResponse:
    """
    Transcribe a staged audio file strictly through the online OpenAI Audio API.

    Raises HTTP 503 if the backend OpenAI API key is not configured.
    """
    if not settings.openai_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="OpenAI API key is not configured on the backend. Online transcription requires OPENAI_API_KEY.",
        )

    selected_model = _select_model(model, settings)
    explicit_iso_lang, _ = resolve_language_metadata(language)
    client = client_factory(settings)

    try:
        with staged_audio.temp_path.open("rb") as audio_stream:
            api_kwargs = _build_api_kwargs(
                model=selected_model,
                file_obj=(staged_audio.original_filename, audio_stream),
                explicit_iso_lang=explicit_iso_lang,
                prompt=prompt,
            )
            response = client.audio.transcriptions.create(**api_kwargs)
    except openai.AuthenticationError as exc:
        logger.error("OpenAI authentication failed during transcription.")
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream AI provider rejected the configured API credentials.",
        ) from exc
    except openai.RateLimitError as exc:
        logger.warning("OpenAI rate limit reached during transcription.")
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Online AI transcription rate limit reached. Please try again shortly.",
        ) from exc
    except openai.APITimeoutError as exc:
        logger.warning("OpenAI request timed out for file %s.", staged_audio.original_filename)
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Online AI transcription request timed out.",
        ) from exc
    except openai.BadRequestError as exc:
        logger.warning("OpenAI bad request for %s: %s", staged_audio.original_filename, exc)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Audio transcription request rejected by AI provider: {getattr(exc, 'message', str(exc))}",
        ) from exc
    except openai.APIConnectionError as exc:
        logger.error("Could not connect to OpenAI API: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Unable to reach the online AI transcription provider.",
        ) from exc
    except openai.APIError as exc:
        logger.error("OpenAI API error: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Upstream online AI transcription service error.",
        ) from exc

    transcript_text = getattr(response, "text", None)
    if transcript_text is None and isinstance(response, str):
        transcript_text = response
    transcript_text = (transcript_text or "").strip()

    det_code, det_name, lang_source = _extract_detected_language(response, explicit_iso_lang)
    confidence = _compute_confidence_from_logprobs(getattr(response, "logprobs", None))
    segments = _extract_segments(response)
    duration_seconds = _extract_duration(response, staged_audio)
    usage_data = _extract_usage(response)

    logger.info(
        "Transcribed file=%s model=%s language=%s source=%s size=%dB",
        staged_audio.original_filename,
        selected_model,
        det_code or "unknown",
        lang_source,
        staged_audio.file_size_bytes,
    )

    return TranscriptionResponse(
        filename=staged_audio.original_filename,
        transcript_text=transcript_text,
        detected_language=det_code,
        detected_language_name=det_name,
        language_source=lang_source,
        confidence=confidence,
        selected_model=selected_model,
        audio_duration_seconds=duration_seconds,
        file_size_bytes=staged_audio.file_size_bytes,
        processing_status="completed",
        transcription_mode=transcription_mode,
        supports_diarization=SUPPORTED_TRANSCRIPTION_MODELS[selected_model]["supports_diarization"],
        supports_timestamps=SUPPORTED_TRANSCRIPTION_MODELS[selected_model]["supports_timestamps"],
        segments=segments,
        usage=usage_data,
        disclaimer=LANGUAGE_DISCLAIMER,
        created_at=datetime.now(timezone.utc),
    )
