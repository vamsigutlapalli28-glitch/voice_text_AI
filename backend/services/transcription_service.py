"""Online-only Google Gemini Audio Transcription service."""

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional

from fastapi import HTTPException, status
from pydantic import BaseModel, Field

from config import Settings
from schemas.transcription import TranscriptSegment, TranscriptionResponse
from services.audio_service import StagedAudioFile
from services.gemini_service import (
    GeminiClientFactory,
    create_gemini_client,
    generate_gemini_audio_json,
    resolve_audio_mime_type,
)
from services.language_service import LANGUAGE_DISCLAIMER, resolve_language_metadata

logger = logging.getLogger("voicetext_ai.transcription")

SUPPORTED_TRANSCRIPTION_MODELS: Dict[str, Dict[str, Any]] = {
    "gemini-3.5-transcribe": {
        "supports_prompt": True,
        "supports_diarization": True,
        "supports_timestamps": True,
    },
    "gemini-3.8-flash": {
        "supports_prompt": True,
        "supports_diarization": True,
        "supports_timestamps": True,
    },
}


class _GeminiSegmentSchema(BaseModel):
    start: Optional[float] = None
    end: Optional[float] = None
    speaker: Optional[str] = None
    text: str


class _GeminiTranscriptionSchema(BaseModel):
    transcript_text: str = Field(default="")
    detected_language_code: Optional[str] = None
    duration_seconds: Optional[float] = None
    confidence: Optional[float] = None
    segments: List[_GeminiSegmentSchema] = Field(default_factory=list)


def _select_model(requested_model: Optional[str], settings: Settings) -> str:
    """Validate and select a supported online Gemini transcription model."""
    selected = (requested_model or settings.gemini_transcribe_model).strip()
    if selected in SUPPORTED_TRANSCRIPTION_MODELS:
        return selected
    if selected == (settings.gemini_transcribe_model or "").strip() and selected.lower().startswith("gemini-"):
        return selected
    allowed = ", ".join(SUPPORTED_TRANSCRIPTION_MODELS.keys())
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Unsupported transcription model '{selected}'. Supported online Gemini models: {allowed}.",
    )


def _build_transcription_prompts(
    explicit_iso_lang: Optional[str],
    explicit_lang_name: Optional[str],
    prompt: Optional[str],
) -> tuple[str, str]:
    """Build system instruction and user prompt for Gemini audio transcription."""
    system_instruction = (
        "You are a precise multilingual automatic speech recognition (ASR) engine. "
        "Transcribe the spoken audio verbatim in the exact spoken language and its standard native script. "
        "NEVER translate the spoken words into another language. "
        "If no speech is audible, return an empty transcript_text. "
        "Respond strictly as JSON matching the requested schema."
    )

    lines = [
        "Transcribe the attached audio accurately.",
        "- Return `transcript_text` with clean punctuation and capitalization in the spoken language's native script.",
        "- Return `detected_language_code` as the ISO-639-1 two-letter code (e.g., en, te, hi, ta, kn, ml, bn, mr, gu).",
        "- Return `duration_seconds` if determinable from the audio.",
        "- Return `segments` as time-aligned segments (`start`, `end`, `speaker`, `text`); assign speaker labels like A, B only when distinct speakers are audible.",
    ]
    if explicit_iso_lang:
        lang_label = f"{explicit_lang_name} ({explicit_iso_lang})" if explicit_lang_name else explicit_iso_lang
        lines.append(f"- The spoken audio language is {lang_label}; transcribe in {lang_label}.")
    else:
        lines.append("- Automatically detect the spoken language.")

    if prompt and prompt.strip():
        lines.append(f"- Context / vocabulary hint: {prompt.strip()}")

    return system_instruction, "\n".join(lines)


def transcribe_audio_file(
    staged_audio: StagedAudioFile,
    settings: Settings,
    language: Optional[str] = None,
    model: Optional[str] = None,
    prompt: Optional[str] = None,
    transcription_mode: str = "online_batch",
    client_factory: GeminiClientFactory = create_gemini_client,
) -> TranscriptionResponse:
    """
    Transcribe a staged audio file strictly through the online Google Gemini API.

    Raises HTTP 503 if GEMINI_API_KEY is not configured.
    """
    selected_model = _select_model(model, settings)
    mime_type = resolve_audio_mime_type(staged_audio.extension)
    explicit_iso_lang, explicit_lang_name = resolve_language_metadata(language)
    system_instruction, prompt_text = _build_transcription_prompts(
        explicit_iso_lang=explicit_iso_lang,
        explicit_lang_name=explicit_lang_name,
        prompt=prompt,
    )

    parsed, usage_data = generate_gemini_audio_json(
        settings=settings,
        model=selected_model,
        audio_path=staged_audio.temp_path,
        mime_type=mime_type,
        file_size_bytes=staged_audio.file_size_bytes,
        system_instruction=system_instruction,
        prompt_text=prompt_text,
        response_schema=_GeminiTranscriptionSchema,
        operation="audio_transcription",
        client_factory=client_factory,
    )

    transcript_text = str(parsed.get("transcript_text") or "").strip()

    if explicit_iso_lang:
        det_code, det_name = explicit_iso_lang, explicit_lang_name
        lang_source = "user-selected"
    else:
        raw_det = parsed.get("detected_language_code")
        det_code, det_name = resolve_language_metadata(raw_det if isinstance(raw_det, str) else None)
        lang_source = "auto-detected"

    raw_conf = parsed.get("confidence")
    confidence: Optional[float] = None
    if isinstance(raw_conf, (int, float)) and 0.0 <= float(raw_conf) <= 1.0:
        confidence = round(float(raw_conf), 4)

    raw_duration = parsed.get("duration_seconds")
    duration_seconds = staged_audio.duration_seconds
    if duration_seconds is None and isinstance(raw_duration, (int, float)) and float(raw_duration) >= 0:
        duration_seconds = round(float(raw_duration), 2)

    segments: List[TranscriptSegment] = []
    for idx, seg in enumerate(parsed.get("segments") or []):
        if not isinstance(seg, dict):
            continue
        seg_text = str(seg.get("text") or "").strip()
        if not seg_text:
            continue
        start_val = seg.get("start")
        end_val = seg.get("end")
        speaker_val = seg.get("speaker")
        segments.append(
            TranscriptSegment(
                id=idx,
                start=float(start_val) if isinstance(start_val, (int, float)) else None,
                end=float(end_val) if isinstance(end_val, (int, float)) else None,
                text=seg_text,
                speaker=str(speaker_val).strip() if speaker_val else None,
            )
        )

    caps = SUPPORTED_TRANSCRIPTION_MODELS.get(
        selected_model,
        {"supports_diarization": True, "supports_timestamps": True},
    )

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
        supports_diarization=bool(caps["supports_diarization"]),
        supports_timestamps=bool(caps["supports_timestamps"]),
        segments=segments,
        usage=usage_data,
        disclaimer=LANGUAGE_DISCLAIMER,
        created_at=datetime.now(timezone.utc),
    )
