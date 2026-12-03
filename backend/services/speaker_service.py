"""Speaker diarization normalization, chronological preservation, and per-segment language detection."""

from dataclasses import dataclass, field
import json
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

UNATTRIBUTED_LABEL = "Unattributed"
UNATTRIBUTED_DISPLAY_NAME = "Unattributed Transcript"
UNATTRIBUTED_KEY = "unattributed"
UNATTRIBUTED_COLOR = "#64748b"

# Matches inline: "**Speaker 1:** hello", "[00:01 - 00:04] spk_2: hello", "Person 1 [1.2s-3.4s]: hello"
_INLINE_SPEAKER_RE = re.compile(
    r"^\s*(?:\[(\d{1,2}:?\d{0,2}:?\d{0,2}(?:\.\d+)?|\d+(?:\.\d+)?)s?\s*[-–]\s*"
    r"(\d{1,2}:?\d{0,2}:?\d{0,2}(?:\.\d+)?|\d+(?:\.\d+)?)s?\]\s*)?"
    r"(?:\*{1,2})?((?:speaker|person|spk)[ _-]?\d+|[A-Z])(?:\*{1,2})?"
    r"(?:\s*(?:\[|\()(\d{1,2}:?\d{0,2}:?\d{0,2}(?:\.\d+)?|\d+(?:\.\d+)?)s?\s*[-–]\s*"
    r"(\d{1,2}:?\d{0,2}:?\d{0,2}(?:\.\d+)?|\d+(?:\.\d+)?)s?(?:\]|\)))?"
    r"\s*:\s*(?:\*{1,2})?\s*(.+?)\s*$",
    re.IGNORECASE,
)

# Matches standalone speaker headers like "**Speaker 1**" or "Speaker 2:" followed by lines of speech
_HEADER_SPEAKER_RE = re.compile(
    r"^\s*(?:\*{1,2})?((?:speaker|person|spk)[ _-]?\d+)(?:\s*(?:\[|\()(\d{1,2}:?\d{0,2}:?\d{0,2}(?:\.\d+)?|\d+(?:\.\d+)?)s?\s*[-–]\s*"
    r"(\d{1,2}:?\d{0,2}:?\d{0,2}(?:\.\d+)?|\d+(?:\.\d+)?)s?(?:\]|\)))?(?:\*{1,2})?:?\s*$",
    re.IGNORECASE,
)


@dataclass
class NormalizedSpeakerInfo:
    """Canonical speaker identity ordered by first chronological appearance."""

    canonical_label: str
    speaker_key: str
    display_name: str
    color_hex: str
    raw_keys: List[str] = field(default_factory=list)


@dataclass
class ParsedSegmentInfo:
    """Chronologically ordered speaker utterance prior to database insertion."""

    sequence_number: int
    speaker_label: str
    speaker_key: str
    original_text: str
    start_time: Optional[float] = None
    end_time: Optional[float] = None
    detected_language: Optional[str] = None
    detected_language_name: Optional[str] = None
    confidence: Optional[float] = None


@dataclass
class DiarizedConversationParseResult:
    """Ordered speakers, ordered turns, attribution state, and honest warnings for a recording."""

    speakers: List[NormalizedSpeakerInfo]
    segments: List[ParsedSegmentInfo]
    diarization_status: str = "diarized"  # diarized | single_speaker | unattributed
    speaker_attribution_missing: bool = False
    experimental_speaker_warning: bool = False
    warning_message: Optional[str] = None


class _SegmentLangItemSchema(BaseModel):
    sequence_number: int
    language_code: str


class _SegmentLangBatchSchema(BaseModel):
    items: List[_SegmentLangItemSchema] = Field(default_factory=list)


def _parse_timestamp_token(token: Optional[str]) -> Optional[float]:
    """Parse '1.8', '1.8s', '01:05', or '00:01:05.2' into float seconds."""
    if not token:
        return None
    cleaned = token.strip().rstrip("s")
    if ":" not in cleaned:
        try:
            return round(float(cleaned), 3)
        except ValueError:
            return None
    parts = cleaned.split(":")
    try:
        nums = [float(p) for p in parts]
    except ValueError:
        return None
    if len(nums) == 2:
        return round(nums[0] * 60.0 + nums[1], 3)
    if len(nums) == 3:
        return round(nums[0] * 3600.0 + nums[1] * 60.0 + nums[2], 3)
    return None


def speaker_label_to_key(label: Optional[str]) -> str:
    """Convert 'Speaker 1' -> 'speaker_1' or 'Unattributed' -> 'unattributed'."""
    cleaned = (label or "").strip().lower()
    if not cleaned or cleaned == "unattributed":
        return UNATTRIBUTED_KEY
    normalized = re.sub(r"[^a-z0-9]+", "_", cleaned).strip("_")
    return normalized or UNATTRIBUTED_KEY


def normalize_raw_speaker_key(raw_speaker: Optional[str]) -> Optional[str]:
    """Normalize heterogeneous SDK speaker identifiers, returning None when attribution is absent."""
    cleaned = (raw_speaker or "").strip()
    if not cleaned:
        return None
    norm = re.sub(r"[^a-z0-9]+", "_", cleaned.lower()).strip("_")
    return norm or None


def _assign_speaker(
    raw_speaker: Optional[str],
    speaker_map: Dict[str, NormalizedSpeakerInfo],
    speakers_ordered: List[NormalizedSpeakerInfo],
) -> NormalizedSpeakerInfo:
    """Map explicit raw speaker label to consistent 'Speaker N', or 'Unattributed' if absent."""
    key = normalize_raw_speaker_key(raw_speaker)
    if key is None:
        if UNATTRIBUTED_KEY in speaker_map:
            return speaker_map[UNATTRIBUTED_KEY]
        info = NormalizedSpeakerInfo(
            canonical_label=UNATTRIBUTED_LABEL,
            speaker_key=UNATTRIBUTED_KEY,
            display_name=UNATTRIBUTED_DISPLAY_NAME,
            color_hex=UNATTRIBUTED_COLOR,
            raw_keys=[],
        )
        speaker_map[UNATTRIBUTED_KEY] = info
        speakers_ordered.append(info)
        return info

    if key in speaker_map:
        return speaker_map[key]

    numbered = sum(1 for spk in speakers_ordered if spk.speaker_key != UNATTRIBUTED_KEY) + 1
    canonical = f"Speaker {numbered}"
    color = SPEAKER_COLOR_PALETTE[(numbered - 1) % len(SPEAKER_COLOR_PALETTE)]
    info = NormalizedSpeakerInfo(
        canonical_label=canonical,
        speaker_key=f"speaker_{numbered}",
        display_name=canonical,
        color_hex=color,
        raw_keys=[raw_speaker or canonical],
    )
    speaker_map[key] = info
    speakers_ordered.append(info)
    return info


def _parse_json_segments(text: str) -> Optional[List[Dict[str, Any]]]:
    """Parse JSON segment payloads if text contains structured speaker segments."""
    cleaned = (text or "").strip()
    if not (cleaned.startswith("{") or cleaned.startswith("[")):
        return None
    try:
        loaded = json.loads(cleaned)
    except json.JSONDecodeError:
        return None

    items = loaded.get("segments") if isinstance(loaded, dict) else loaded
    if not isinstance(items, list):
        return None

    rows: List[Dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        seg_text = str(item.get("text") or item.get("original_text") or "").strip()
        if not seg_text:
            continue
        rows.append(
            {
                "speaker": item.get("speaker") or item.get("speaker_label") or item.get("speaker_id"),
                "start": item.get("start") if item.get("start") is not None else item.get("start_time"),
                "end": item.get("end") if item.get("end") is not None else item.get("end_time"),
                "text": seg_text,
                "language_code": item.get("language_code") or item.get("detected_language"),
                "confidence": item.get("confidence"),
            }
        )
    return rows or None


def parse_plain_text_speaker_turns(text: str) -> tuple[List[Dict[str, Any]], bool]:
    """
    Parse speaker-labelled turns from Markdown, labeled lines, or JSON text.

    Returns (rows, has_explicit_speaker_labels).
    Never merges non-adjacent turns and never fabricates speaker labels when none exist.
    """
    json_rows = _parse_json_segments(text)
    if json_rows is not None:
        has_labels = any(normalize_raw_speaker_key(r.get("speaker")) is not None for r in json_rows)
        return json_rows, has_labels

    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    if not lines:
        return [], False

    parsed_rows: List[Dict[str, Any]] = []
    current_header_spk: Optional[str] = None
    current_header_start: Optional[float] = None
    current_header_end: Optional[float] = None
    explicit_matches = 0

    for line in lines:
        inline_match = _INLINE_SPEAKER_RE.match(line)
        if inline_match:
            explicit_matches += 1
            current_header_spk = None
            pre_s, pre_e, spk, post_s, post_e, body = inline_match.groups()
            start_val = _parse_timestamp_token(pre_s or post_s)
            end_val = _parse_timestamp_token(pre_e or post_e)
            parsed_rows.append(
                {
                    "speaker": spk.strip(),
                    "start": start_val,
                    "end": end_val,
                    "text": body.strip(),
                    "language_code": None,
                }
            )
            continue

        header_match = _HEADER_SPEAKER_RE.match(line)
        if header_match:
            explicit_matches += 1
            spk, h_start, h_end = header_match.groups()
            current_header_spk = spk.strip()
            current_header_start = _parse_timestamp_token(h_start)
            current_header_end = _parse_timestamp_token(h_end)
            continue

        if current_header_spk is not None:
            parsed_rows.append(
                {
                    "speaker": current_header_spk,
                    "start": current_header_start,
                    "end": current_header_end,
                    "text": line,
                    "language_code": None,
                }
            )
            # Clear timestamps after first line under header; keep speaker for continuation lines until next header.
            current_header_start = None
            current_header_end = None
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

    if explicit_matches >= 1:
        # Assign previous explicit speaker only to unprefixed continuation lines following a labelled turn.
        last_spk: Optional[str] = None
        for row in parsed_rows:
            if row["speaker"]:
                last_spk = row["speaker"]
            elif last_spk:
                row["speaker"] = last_spk
        return parsed_rows, True

    return [
        {
            "speaker": None,
            "start": None,
            "end": None,
            "text": text.strip(),
            "language_code": None,
        }
    ], False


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
            "Unable to classify missing segment languages; preserving original text | cid=%s | err=%s | status=%s",
            get_correlation_id(),
            type(exc).__name__,
            getattr(exc, "status_code", "n/a"),
        )


def parse_diarized_segments(
    extracted: ExtractedAudioResult,
    *,
    settings: Settings,
    explicit_language: Optional[str] = None,
    skip_language_ai: bool = False,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> DiarizedConversationParseResult:
    """
    Convert raw Gemini audio response into chronologically ordered speakers & turns.

    Preserves exact alternating conversation order (Speaker 1 -> Speaker 2 -> Speaker 1...),
    never silently replaces missing speaker labels with Speaker 1, and tracks diarization_status.
    """
    raw_segments = list(extracted.segments or [])
    if raw_segments:
        has_explicit_speakers = any(
            normalize_raw_speaker_key(seg.get("speaker")) is not None for seg in raw_segments
        )
        if not has_explicit_speakers and len(raw_segments) == 1:
            single_text = str(raw_segments[0].get("text") or "")
            inline_rows, inline_has_speakers = parse_plain_text_speaker_turns(single_text)
            if inline_has_speakers:
                raw_segments = inline_rows
                has_explicit_speakers = True
    else:
        raw_segments, has_explicit_speakers = parse_plain_text_speaker_turns(extracted.text)

    speaker_map: Dict[str, NormalizedSpeakerInfo] = {}
    speakers_ordered: List[NormalizedSpeakerInfo] = []
    parsed_segments: List[ParsedSegmentInfo] = []

    for raw in raw_segments:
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
                speaker_key=speaker_info.speaker_key,
                original_text=text_val,
                start_time=float(start_val) if isinstance(start_val, (int, float)) else None,
                end_time=float(end_val) if isinstance(end_val, (int, float)) else None,
                detected_language=iso_code,
                detected_language_name=lang_name,
                confidence=raw.get("confidence") if isinstance(raw.get("confidence"), (int, float)) else None,
            )
        )

    if not parsed_segments and (extracted.text or "").strip():
        speaker_info = _assign_speaker(None, speaker_map, speakers_ordered)
        iso_code, lang_name = resolve_language_metadata(extracted.language_code)
        parsed_segments.append(
            ParsedSegmentInfo(
                sequence_number=1,
                speaker_label=speaker_info.canonical_label,
                speaker_key=speaker_info.speaker_key,
                original_text=extracted.text.strip(),
                detected_language=iso_code,
                detected_language_name=lang_name,
            )
        )

    if not skip_language_ai:
        _fill_missing_segment_languages(
            segments=parsed_segments,
            explicit_language=explicit_language,
            settings=settings,
            client_factory=client_factory,
        )
    elif explicit_language:
        exp_code, exp_name = resolve_language_metadata(explicit_language)
        if exp_code:
            for seg in parsed_segments:
                if not seg.detected_language:
                    seg.detected_language = exp_code
                    seg.detected_language_name = exp_name

    attributed_speakers = [s for s in speakers_ordered if s.speaker_key != UNATTRIBUTED_KEY]
    attribution_missing = (not has_explicit_speakers) or (len(attributed_speakers) == 0)

    if attribution_missing:
        diarization_status = "unattributed"
    elif len(attributed_speakers) >= 2:
        diarization_status = "diarized"
    else:
        diarization_status = "single_speaker"

    warnings: List[str] = []
    exp_warning = len(attributed_speakers) >= 3
    if exp_warning:
        warnings.append(
            f"Detected {len(attributed_speakers)} speakers. Attribution involving 3 or more speakers "
            "is experimental; review speaker labels and rename or reassign segments if needed."
        )
    if len(attributed_speakers) > 8:
        warnings.append(
            "More than 8 speakers detected; Gemini speaker separation supports up to 8 speakers reliably."
        )
    if attribution_missing:
        warnings.append(
            "Speaker labels were not returned by Gemini for this audio recording; transcript was kept "
            "as unattributed text rather than fabricating a speaker label."
        )

    logger.info(
        "Parsed conversation turns | cid=%s | status=%s | speakers=%d | segments=%d | attribution_missing=%s",
        get_correlation_id(),
        diarization_status,
        len(speakers_ordered),
        len(parsed_segments),
        attribution_missing,
    )

    return DiarizedConversationParseResult(
        speakers=speakers_ordered,
        segments=parsed_segments,
        diarization_status=diarization_status,
        speaker_attribution_missing=attribution_missing,
        experimental_speaker_warning=exp_warning,
        warning_message=" ".join(warnings) if warnings else None,
    )
