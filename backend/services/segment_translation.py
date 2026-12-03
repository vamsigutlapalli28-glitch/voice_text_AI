"""Individual segment-by-segment translation service using Google Gemini text model."""

import logging
from typing import Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from config import Settings
from database.models import Conversation, ConversationSegment, SegmentTranslation
from services.gemini_service import (
    GeminiClientFactory,
    create_gemini_client,
    generate_gemini_text,
    get_correlation_id,
)
from services.language_service import resolve_language_metadata

logger = logging.getLogger("voicetext_ai.segment_translation")


def _upsert_translation_row(
    *,
    db: Session,
    segment_id: int,
    target_code: str,
    target_name: str,
    translated_text: str,
    translation_status: str,
    model_used: str,
) -> SegmentTranslation:
    """Create or update a SegmentTranslation row cleanly."""
    existing = (
        db.query(SegmentTranslation)
        .filter(
            SegmentTranslation.segment_id == segment_id,
            SegmentTranslation.target_language == target_code,
        )
        .first()
    )
    if existing:
        existing.target_language_name = target_name
        existing.translated_text = translated_text
        existing.translation_status = translation_status
        existing.model_used = model_used
        db.flush()
        return existing

    created = SegmentTranslation(
        segment_id=segment_id,
        target_language=target_code,
        target_language_name=target_name,
        translated_text=translated_text,
        translation_status=translation_status,
        model_used=model_used,
    )
    db.add(created)
    db.flush()
    return created


def translate_single_segment(
    *,
    db: Session,
    segment: ConversationSegment,
    target_language: str,
    settings: Settings,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> SegmentTranslation:
    """
    Translate a single conversation segment into target_language.

    Preserves the segment's original_text untouched and stores exact per-segment translation.
    """
    target_code, target_name = resolve_language_metadata(target_language)
    clean_target_code = target_code or target_language.strip().lower()
    clean_target_name = target_name or target_language.strip()

    source_code = (segment.detected_language or "").strip().lower()
    source_name = segment.detected_language_name
    model_used = settings.effective_text_model

    # If the spoken segment is already in the target language, keep exact text without extra AI latency.
    if source_code and source_code == clean_target_code:
        row = _upsert_translation_row(
            db=db,
            segment_id=segment.id,
            target_code=clean_target_code,
            target_name=clean_target_name,
            translated_text=segment.original_text,
            translation_status="same_language",
            model_used=model_used,
        )
        db.commit()
        db.refresh(row)
        return row

    source_hint = f" from {source_name or source_code}" if source_code else ""
    system_instruction = (
        f"You are a precise conversational translator. Translate this single spoken utterance"
        f"{source_hint} into {clean_target_name}. Preserve speaker tone, names, numbers, and exact meaning. "
        "Return ONLY the translated text with no quotes or commentary."
    )

    translated_text = generate_gemini_text(
        settings=settings,
        model=model_used,
        system_instruction=system_instruction,
        user_prompt=segment.original_text,
        temperature=0.1,
        operation="segment_translation",
        client_factory=client_factory,
    )

    row = _upsert_translation_row(
        db=db,
        segment_id=segment.id,
        target_code=clean_target_code,
        target_name=clean_target_name,
        translated_text=translated_text.strip(),
        translation_status="completed",
        model_used=model_used,
    )
    db.commit()
    db.refresh(row)
    return row


def translate_conversation_segments(
    *,
    db: Session,
    conversation: Conversation,
    target_language: str,
    settings: Settings,
    client_factory: GeminiClientFactory = create_gemini_client,
    force: bool = False,
) -> Tuple[int, int]:
    """
    Translate every segment of a conversation separately in chronological order.

    Returns (translated_count, failed_count). Never discards original transcriptions if
    individual segment translations fail.
    """
    target_code, _ = resolve_language_metadata(target_language)
    clean_target_code = target_code or target_language.strip().lower()

    ordered_segments = (
        db.query(ConversationSegment)
        .filter(ConversationSegment.conversation_id == conversation.id)
        .order_by(ConversationSegment.sequence_number.asc())
        .all()
    )

    translated_count = 0
    failed_count = 0
    for seg in ordered_segments:
        if not force:
            already = next(
                (tr for tr in seg.translations if tr.target_language == clean_target_code),
                None,
            )
            if already and already.translated_text:
                translated_count += 1
                continue

        try:
            translate_single_segment(
                db=db,
                segment=seg,
                target_language=clean_target_code,
                settings=settings,
                client_factory=client_factory,
            )
            translated_count += 1
        except HTTPException as exc:
            failed_count += 1
            logger.warning(
                "Partial translation failure | cid=%s | conv_id=%s | seq=%s | status=%s",
                get_correlation_id(),
                conversation.id,
                seg.sequence_number,
                exc.status_code,
            )

    return translated_count, failed_count
