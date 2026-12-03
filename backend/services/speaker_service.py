"""Speaker diarization normalization, chronological preservation, and per-segment language detection."""

from dataclasses import dataclass, field
import logging
import re
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from pydantic import BaseModel, Field

from config import Settings
from services.gemini_service import (
    ExtractedAudioResult,
    GeminiClientFactory,
    create_gemini_client,
    generate_gemini_json,
    get_correlation_id,
)
from services.language_service import resolve_language_metadata

logger = logging.getLogger("voicetext_ai.speakers")

SPEAKER_COLOR_PALETTE: List[str] = [
    "#8b5cf6",  # Violet
    "#3b82f6",  # Blue
    "#10b981",  # Emerald
    "#f59e0b",  # Amber
    "#ec4899",  # Pink
    "#06b6d4",  # Cyan
    "#f97316",  # Orange
    "#84cc16",  # Lime
]

_SPEAKER_LINE_RE = re.compile(
    r"^\s*(?:\[(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\]\s*)?"
    r"((?:speaker|spk)[ _-]?\d+|[A-Z])\s*:\s*(.+?)\s*$",
    re.IGNORECASE,
)


@dataclass
class NormalizedSpeakerInfo:
    """Canonical speaker identity ordered by first chronological appearance."""

    canonical_label: str
    display_name: str
    color_hex: str
    raw_keys: List[str] = field(default_factory=list)


@dataclass
class ParsedSegmentInfo:
    """Chronologically ordered speaker utterance prior to database insertion."""

    sequence_number: int
    speaker_label: str
    original_text: str
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    detected_language: Optional[str] = None
    detected_language_name: Optional[str] = None
    confidence: Optional[float] = None


@dataclass
class DiarizedConversationParseResult:
    """Ordered speakers, ordered turns, and honest warnings for a recording."""

    speakers: List[NormalizedSpeakerInfo]
    segments: List[ParsedSegmentInfo]
    experimental_speaker_warning: bool = False
    warning_message: Optional[str] = None


class _SegmentLangItemSchema(BaseModel):
    sequence_number: int
    language_code: str


class _SegmentLangBatchSchema(BaseModel):
    items: List[_SegmentLangItemSchema] = Field(default_factory=list)


def normalize_raw_speaker_key(raw_speaker: Optional[str]) -> str:
    """Normalize heterogeneous SDK speaker identifiers before mapping to Speaker 1..N."""
    cleaned = (raw_speaker or "").strip()
    if not cleaned:
        return "speaker_default_1"
    return re.sub(r"[^a-z0-9]+", "_", cleaned.lower()).strip("_") or "speaker_default_1"


def _assign_speaker(
    raw_speaker: Optional[str],
    speaker_map: Dict[str, NormalizedSpeakerInfo],
    speakers_ordered: List[NormalizedSpeakerInfo],
) -> NormalizedSpeakerInfo:
    """Map raw speaker label deterministically to consistent 'Speaker N' in first-appearance order."""
    key = normalize_raw_speaker_key(raw_speaker)
    if key in speaker_map:
        return speaker_map[key]

    idx = len(speakers_ordered) + 1
    canonical = f"Speaker {idx}"
    color = SPEAKER_COLOR_PALETTE[(idx - 1) % len(SPEAKER_COLOR_PALETTE)]
    info = NormalizedSpeakerInfo(
        canonical_label=canonical,
        display_name=canonical,
        color_hex=color,
        raw_keys=[raw_speaker or canonical],
    )
    speaker_map[key] = info
    speakers_ordered.append(info)
    return info


def _parse_plain_text_lines(text: str) -> List[Dict[str, Any]]:
    """
    Parse plain text transcript if explicit 'Speaker X:' markers exist on lines.

    Never merges non-adjacent speaker turns and never splits/rewrites plain prose artificially.
    """
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return []

    parsed_rows: List[Dict[str, Any]] = []
    matched_speaker_lines = 0
    for line in lines:
        match = _SPEAKER_LINE_RE.match(line)
        if match:
            matched_speaker_lines += 1
            start_s, end_s, spk, body = match.groups()
            parsed_rows.append(
                {
                    "speaker": spk.strip(),
                    "start": float(start_s) if start_s is not None else None,
                    "end": float(end_s) if end_s is not None else None,
                    "text": body.strip(),
                    "language_code": None,
                }
            )
        else:
            parsed_rows.append(
                {
                    "speaker": None,
                    "start": None,
                    "end": None,
                    "text": line,
                    "language_code": None,
                }
            )

    if matched_speaker_lines >= 1:
        # Inherit previous speaker only for unprefixed continuation lines inside the same turn.
        last_spk = "Speaker 1"
        for row in parsed_rows:
            if row["speaker"]:
                last_spk = row["speaker"]
            else:
                row["speaker"] = last_spk
        return parsed_rows

    return [
        {
            "speaker": "Speaker 1",
            "start": None,
            "end": None,
            "text": text.strip(),
            "language_code": None,
        }
    ]


def _fill_missing_segment_languages(
    *,
    segments: List[ParsedSegmentInfo],
    explicit_language: Optional[str],
    settings: Settings,
    client_factory: GeminiClientFactory,
) -> None:
    """Identify per-segment ISO-639-1 language codes via Gemini text model without altering text."""
    explicit_code, explicit_name = resolve_language_metadata(explicit_language)
    if explicit_code:
        for seg in segments:
            if not seg.detected_language:
                seg.detected_language = explicit_code
                seg.detected_language_name = explicit_name
        return

    missing = [seg for seg in segments if not seg.detected_language]
    if not missing:
        return

    payload_lines = [f"[{seg.sequence_number}] {seg.original_text}" for seg in missing]
    system_instruction = (
        "Identify the primary spoken language for each numbered speech segment.\n"
        "Return strict JSON matching the schema with ISO-639-1 two-letter codes "
        "(e.g. 'te', 'hi', 'en', 'ta', 'kn', 'ml', 'bn', 'mr', 'gu').\n"
        "NEVER translate or rewrite the text."
    )
    try:
        parsed = generate_gemini_json(
            settings=settings,
            model=settings.effective_text_model,
            system_instruction=system_instruction,
            user_prompt="\n".join(payload_lines),
            response_schema=_SegmentLangBatchSchema,
            temperature=0.0,
            operation="segment_language_detection",
            client_factory=client_factory,
        )
        validated = _SegmentLangBatchSchema.model_validate(parsed)
        by_seq = {item.sequence_number: item.language_code for item in validated.items}
        for seg in missing:
            raw_code = by_seq.get(seg.sequence_number)
            iso_code, lang_name = resolve_language_metadata(raw_code)
            if iso_code:
                seg.detected_language = iso_code
                seg.detected_language_name = lang_name
    except (HTTPException, ValueError) as exc:
        logger.warning(
            "Unable to classify missing segment languages; preserving original text | cid=%s | err=%s",
            get_correlation_id(),
            type(exc).__name__,
        )


def parse_diarized_segments(
    extracted: ExtractedAudioResult,
    *,
    settings: Settings,
    explicit_language: Optional[str] = None,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> DiarizedConversationParseResult:
    """
    Convert raw Gemini audio response into chronologically ordered speakers & turns.

    Preserves exact alternating conversation order (Speaker 1 -> Speaker 2 -> Speaker 1...)
    and populates honest warnings when diarization fell back or 3+ speakers are detected.
    """
    raw_segments = list(extracted.segments or [])
    used_text_fallback = False

    if not raw_segments:
        raw_segments = _parse_plain_text_lines(extracted.text)
        used_text_fallback = len(raw_segments) == 1

    speaker_map: Dict[str, NormalizedSpeakerInfo] = {}
    speakers_ordered: List[NormalizedSpeakerInfo] = []
    parsed_segments: List[ParsedSegmentInfo] = []

    for idx, raw in enumerate(raw_segments, start=1):
        text_val = str(raw.get("text") or "").strip()
        if not text_val:
            continue

        speaker_info = _assign_speaker(raw.get("speaker"), speaker_map, speakers_ordered)
        raw_lang = raw.get("language_code") or extracted.language_code
        iso_code, lang_name = resolve_language_metadata(raw_lang if isinstance(raw_lang, str) else None)

        start_val = raw.get("start")
        end_val = raw.get("end")
        parsed_segments.append(
            ParsedSegmentInfo(
                sequence_number=len(parsed_segments) + 1,
                speaker_label=speaker_info.canonical_label,
                original_text=text_val,
                start_time=float(start_val) if isinstance(start_val, (int, float)) else None,
                end_time=float(end_val) if isinstance(end_val, (int, float)) else None,
                detected_language=iso_code,
                detected_language_name=lang_name,
                confidence=raw.get("confidence") if isinstance(raw.get("confidence"), (int, float)) else None,
            )
        )

    if not parsed_segments and (extracted.text or "").strip():
        speaker_info = _assign_speaker("Speaker 1", speaker_map, speakers_ordered)
        iso_code, lang_name = resolve_language_metadata(extracted.language_code)
        parsed_segments.append(
            ParsedSegmentInfo(
                sequence_number=1,
                speaker_label=speaker_info.canonical_label,
                original_text=extracted.text.strip(),
                detected_language=iso_code,
                detected_language_name=lang_name,
            )
        )

    _fill_missing_segment_languages(
        segments=parsed_segments,
        explicit_language=explicit_language,
        settings=settings,
        client_factory=client_factory,
    )

    warnings: List[str] = []
    exp_warning = len(speakers_ordered) >= 3
    if exp_warning:
        warnings.append(
            f"Detected {len(speakers_ordered)} speakers. Attribution involving 3 or more speakers "
            "is experimental; review speaker labels and rename or reassign segments if needed."
        )
    if len(speakers_ordered) > 8:
        warnings.append(
            "More than 8 speaker turns detected; Gemini speaker separation supports up to 8 speakers reliably."
        )
    if extracted.diarization_fallback_used or (used_text_fallback and len(speakers_ordered) <= 1):
        warnings.append(
            "Native multi-speaker separation metadata was not returned for this recording; "
            "segments were preserved without fabricating speaker labels."
        )

    return DiarizedConversationParseResult(
        speakers=speakers_ordered,
        segments=parsed_segments,
        experimental_speaker_warning=exp_warning,
        warning_message=" ".join(warnings) if warnings else None,
    )
