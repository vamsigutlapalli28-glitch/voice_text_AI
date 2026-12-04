"""Online-only Google Gemini Audio Transcription service."""

from datetime import datetime, timezone
import json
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
    generate_gemini_audio_transcription,
    generate_gemini_diarized_audio,
    generate_gemini_json,
    get_correlation_id,
    resolve_audio_mime_type,
)
from services.language_service import LANGUAGE_DISCLAIMER, resolve_language_metadata
from services.speaker_service import UNATTRIBUTED_KEY, parse_diarized_segments, parse_plain_text_speaker_turns

logger = logging.getLogger("voicetext_ai.transcription")

SUPPORTED_TRANSCRIPTION_MODELS: Dict[str, Dict[str, Any]] = {
    "gemini-3.5-transcribe": {
        "supports_system_instruction": False,
        "supports_json_mode": False,
        "supports_prompt": True,
        "supports_diarization": True,
        "supports_timestamps": True,
    },
    "gemini-3.8-flash": {
        "supports_system_instruction": True,
        "supports_json_mode": True,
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


class _GeminiTranscriptMetadataSchema(BaseModel):
    detected_language_code: Optional[str] = None
    segments: List[_GeminiSegmentSchema] = Field(default_factory=list)


def _select_model(requested_model: Optional[str], settings: Settings) -> str:
    """Validate and select a supported online Gemini transcription model."""
    selected = (requested_model or settings.effective_transcribe_model).strip()
    if selected in SUPPORTED_TRANSCRIPTION_MODELS:
        return selected
    if selected == settings.effective_transcribe_model and selected.lower().startswith("gemini-"):
        return selected
    allowed = ", ".join(SUPPORTED_TRANSCRIPTION_MODELS.keys())
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"Unsupported transcription model '{selected}'. Supported online Gemini models: {allowed}.",
    )


def _build_plain_user_prompt(
    explicit_iso_lang: Optional[str],
    explicit_lang_name: Optional[str],
    prompt: Optional[str],
) -> str:
    """Build ordinary user-content instructions for dedicated transcription models (no system instruction)."""
    lines = [
        "Transcribe the spoken audio verbatim in the exact spoken language and its standard native script.",
        "Do not translate the meaning into another language.",
    ]
    if explicit_iso_lang:
        lang_label = f"{explicit_lang_name} ({explicit_iso_lang})" if explicit_lang_name else explicit_iso_lang
        lines.append(f"Spoken audio language: {lang_label}.")
    if prompt and prompt.strip():
        lines.append(f"Vocabulary or context hint: {prompt.strip()}")
    return "\n".join(lines)


def _build_flash_audio_prompts(
    explicit_iso_lang: Optional[str],
    explicit_lang_name: Optional[str],
    prompt: Optional[str],
) -> tuple[str, str]:
    """Build system instruction and user prompt for multimodal Flash JSON transcription."""
    system_instruction = (
        "You are a precise multilingual automatic speech recognition (ASR) engine. "
        "Transcribe the spoken audio verbatim in the exact spoken language and its standard native script. "
        "NEVER translate the spoken words into another language. "
        "Respond strictly as JSON matching the requested schema."
    )

    lines = [
        "Transcribe the attached audio accurately.",
        "- Return `transcript_text` with clean punctuation and capitalization in the spoken language's native script.",
        "- Return `detected_language_code` as the ISO-639-1 two-letter code (e.g., en, te, hi, ta, kn, ml, bn, mr, gu).",
        "- Return `duration_seconds` if determinable from the audio.",
        "- Return `segments` as time-aligned segments (`start`, `end`, `speaker`, `text`) only when speaker/timing info is audible.",
    ]
    if explicit_iso_lang:
        lang_label = f"{explicit_lang_name} ({explicit_iso_lang})" if explicit_lang_name else explicit_iso_lang
        lines.append(f"- The spoken audio language is {lang_label}; transcribe in {lang_label}.")
    else:
        lines.append("- Automatically detect the spoken language.")

    if prompt and prompt.strip():
        lines.append(f"- Context / vocabulary hint: {prompt.strip()}")

    return system_instruction, "\n".join(lines)


def _normalize_segments(raw_segments: Any) -> List[TranscriptSegment]:
    """Convert raw segment dicts into validated TranscriptSegment models."""
    segments: List[TranscriptSegment] = []
    for idx, seg in enumerate(raw_segments or []):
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
    return segments


def _try_parse_json_transcript(raw_text: str) -> Optional[Dict[str, Any]]:
    """If a response returned structured JSON text containing transcript_text, unpack it cleanly."""
    cleaned = (raw_text or "").strip()
    if not cleaned.startswith("{"):
        return None
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        return None
    if isinstance(parsed, dict) and "transcript_text" in parsed:
        return parsed
    return None


def _structure_transcript_with_text_model(
    *,
    transcript_text: str,
    explicit_iso_lang: Optional[str],
    settings: Settings,
    client_factory: GeminiClientFactory,
) -> tuple[Optional[str], List[TranscriptSegment]]:
    """
    Pass plain transcription output to the Gemini text model (gemini-3.8-flash) for validated
    JSON metadata extraction (ISO-639-1 language code and any explicit speaker turns).
    Never invents timestamps or modifies spoken text.
    """
    system_instruction = (
        "You inspect an existing verbatim speech transcript and return strictly valid JSON metadata.\n"
        "RULES:\n"
        "1. Identify `detected_language_code` as an ISO-639-1 two-letter code (e.g. 'en', 'te', 'hi', 'ta', 'kn', 'ml', 'bn', 'mr', 'gu').\n"
        "2. Populate `segments` ONLY if speaker labels or segment markers already appear in the text; otherwise return [].\n"
        "3. NEVER translate words, summarize, or invent timestamps (leave start/end null unless explicitly written)."
    )
    lang_hint = f"\nExpected language hint: {explicit_iso_lang}" if explicit_iso_lang else ""
    parsed = generate_gemini_json(
        settings=settings,
        model=settings.effective_text_model,
        system_instruction=system_instruction,
        user_prompt=f"Transcript text:{lang_hint}\n\n{transcript_text}",
        response_schema=_GeminiTranscriptMetadataSchema,
        temperature=0.0,
        operation="transcription_metadata_formatting",
        client_factory=client_factory,
    )
    validated = _GeminiTranscriptMetadataSchema.model_validate(parsed)
    seg_dicts = [seg.model_dump() for seg in validated.segments]
    return validated.detected_language_code, _normalize_segments(seg_dicts)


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

    Routes dedicated transcription models (gemini-3.5-transcribe) through a clean audio-first
    pipeline without unsupported developer/system instructions or JSON mode, then delegates
    structured metadata extraction to the Gemini text model when required.
    """
    selected_model = _select_model(model, settings)
    mime_type = resolve_audio_mime_type(staged_audio.extension)
    explicit_iso_lang, explicit_lang_name = resolve_language_metadata(language)
    caps = SUPPORTED_TRANSCRIPTION_MODELS.get(
        selected_model,
        {
            "supports_system_instruction": False,
            "supports_json_mode": False,
            "supports_prompt": True,
            "supports_diarization": True,
            "supports_timestamps": True,
        },
    )

    cid = get_correlation_id()
    raw_det_lang: Optional[str] = None
    raw_conf: Any = None
    raw_duration: Any = None
    usage_data: Optional[Dict[str, Any]] = None
    segments: List[TranscriptSegment] = []

    if caps["supports_system_instruction"] and caps["supports_json_mode"]:
        system_instruction, prompt_text = _build_flash_audio_prompts(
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
        validated = _GeminiTranscriptionSchema.model_validate(parsed)
        transcript_text = validated.transcript_text.strip()
        if not transcript_text:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="No speech could be transcribed from this audio recording (empty transcription).",
            )
        raw_det_lang = validated.detected_language_code
        raw_conf = validated.confidence
        raw_duration = validated.duration_seconds
        segments = _normalize_segments([seg.model_dump() for seg in validated.segments])
    else:
        if caps.get("supports_diarization"):
            extracted = generate_gemini_diarized_audio(
                settings=settings,
                model=selected_model,
                audio_path=staged_audio.temp_path,
                mime_type=mime_type,
                file_size_bytes=staged_audio.file_size_bytes,
                language_hint=explicit_iso_lang,
                operation=(
                    "live_audio_transcription_diarized"
                    if transcription_mode == "online_microphone_batch"
                    else "audio_transcription_diarized"
                ),
                client_factory=client_factory,
            )
        else:
            user_prompt = _build_plain_user_prompt(
                explicit_iso_lang=explicit_iso_lang,
                explicit_lang_name=explicit_lang_name,
                prompt=prompt,
            )
            extracted = generate_gemini_audio_transcription(
                settings=settings,
                model=selected_model,
                audio_path=staged_audio.temp_path,
                mime_type=mime_type,
                file_size_bytes=staged_audio.file_size_bytes,
                user_prompt=user_prompt,
                operation="audio_transcription",
                client_factory=client_factory,
            )
        usage_data = extracted.usage
        json_payload = _try_parse_json_transcript(extracted.text)

        if json_payload is not None:
            transcript_text = str(json_payload.get("transcript_text") or "").strip()
            if not transcript_text:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="No speech could be transcribed from this audio recording (empty transcription).",
                )
            raw_det_lang = json_payload.get("detected_language_code")
            raw_conf = json_payload.get("confidence")
            raw_duration = json_payload.get("duration_seconds")
            segments = _normalize_segments(json_payload.get("segments"))
        else:
            raw_det_lang = extracted.language_code
            parsed = parse_diarized_segments(
                extracted,
                settings=settings,
                explicit_language=explicit_iso_lang,
                skip_language_ai=True,
                client_factory=client_factory,
            )
            if not raw_det_lang:
                for pseg in parsed.segments:
                    if pseg.detected_language:
                        raw_det_lang = pseg.detected_language
                        break

            segments = [
                TranscriptSegment(
                    id=idx,
                    start=pseg.start_time,
                    end=pseg.end_time,
                    text=pseg.original_text,
                    speaker=None if pseg.speaker_key == UNATTRIBUTED_KEY else pseg.speaker_label,
                )
                for idx, pseg in enumerate(parsed.segments)
            ]

            if not parsed.speaker_attribution_missing and len(parsed.segments) >= 2:
                transcript_text = "\n\n".join(
                    f"{pseg.speaker_label}: {pseg.original_text}"
                    for pseg in parsed.segments
                ).strip()
            else:
                transcript_text = extracted.text.strip()

            # Optional text-model metadata enrichment ONLY when language auto-detection is needed
            # and audio response lacked language metadata; never fails completed transcription on 429/5xx.
            if not explicit_iso_lang and not raw_det_lang:
                try:
                    structured_lang, structured_segments = _structure_transcript_with_text_model(
                        transcript_text=transcript_text,
                        explicit_iso_lang=explicit_iso_lang,
                        settings=settings,
                        client_factory=client_factory,
                    )
                    if structured_lang:
                        raw_det_lang = structured_lang
                    if not any(seg.speaker for seg in segments) and any(seg.speaker for seg in structured_segments):
                        segments = structured_segments
                except HTTPException as struct_exc:
                    logger.warning(
                        "Skipping optional JSON metadata structuring after completed transcription | cid=%s | status=%s",
                        cid,
                        struct_exc.status_code,
                    )

    if explicit_iso_lang:
        det_code, det_name = explicit_iso_lang, explicit_lang_name
        lang_source = "user-selected"
    else:
        det_code, det_name = resolve_language_metadata(
            raw_det_lang if isinstance(raw_det_lang, str) else None
        )
        lang_source = "auto-detected"

    confidence: Optional[float] = None
    if isinstance(raw_conf, (int, float)) and 0.0 <= float(raw_conf) <= 1.0:
        confidence = round(float(raw_conf), 4)

    duration_seconds = staged_audio.duration_seconds
    if duration_seconds is None and isinstance(raw_duration, (int, float)) and float(raw_duration) >= 0:
        duration_seconds = round(float(raw_duration), 2)

    has_diarization = any(bool(seg.speaker) for seg in segments)
    has_timestamps = any(seg.start is not None or seg.end is not None for seg in segments)

    logger.info(
        "Transcribed file=%s model=%s language=%s source=%s size=%dB cid=%s",
        staged_audio.original_filename,
        selected_model,
        det_code or "unknown",
        lang_source,
        staged_audio.file_size_bytes,
        cid,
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
        supports_diarization=bool(has_diarization),
        supports_timestamps=bool(has_timestamps),
        segments=segments,
        usage=usage_data,
        disclaimer=LANGUAGE_DISCLAIMER,
        created_at=datetime.now(timezone.utc),
    )
