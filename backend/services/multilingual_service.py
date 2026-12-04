"""Database-backed Multilingual Voice Assistant orchestration, editing, and persistence service."""

import logging
from pathlib import Path
from typing import Any, List, Optional
import uuid

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload, sessionmaker

from config import Settings
from database.models import (
    Conversation,
    ConversationSegment,
    ConversationSpeaker,
    SegmentTranslation,
    User,
)
from schemas.multilingual import (
    CONVERSATION_PIPELINE_STAGES,
    ConversationDetailResponse,
    ConversationSegmentResponse,
    ConversationSpeakerResponse,
    ConversationStatsResponse,
    ConversationStatusResponse,
    ConversationSummaryResponse,
    SegmentTranslationResponse,
)
from services.audio_service import (
    CHUNK_SIZE_BYTES,
    LIVE_AUDIO_EXTENSIONS,
    _probe_wav_duration,
    cleanup_temp_file,
    extract_and_validate_extension,
    sanitize_filename,
    validate_content_type,
)
from services.gemini_service import (
    ExtractedAudioResult,
    GeminiClientFactory,
    create_gemini_client,
    generate_gemini_audio_json,
    generate_gemini_diarized_audio,
    generate_gemini_text,
    get_correlation_id,
    resolve_audio_mime_type,
)
from services.language_service import resolve_language_metadata
from services.segment_translation import (
    _upsert_translation_row,
    translate_conversation_segments,
    translate_single_segment,
)
from services.speaker_service import (
    UNATTRIBUTED_LABEL,
    parse_diarized_segments,
    speaker_label_to_key,
)
from services.transliteration_service import (
    ROMANIZATION_LANGUAGE_SPECS,
    transliterate_to_roman,
)

logger = logging.getLogger("voicetext_ai.multilingual")


def _update_stage(db: Session, conversation: Conversation, *, conv_status: str, stage: str) -> None:
    """Persist intermediate pipeline progress safely."""
    conversation.status = conv_status
    conversation.current_stage = stage
    db.commit()


def _safe_stage_index(stage: str) -> int:
    try:
        return CONVERSATION_PIPELINE_STAGES.index(stage)
    except ValueError:
        return 0


def _delete_audio_file_if_present(raw_path: Optional[str]) -> None:
    if not raw_path:
        return
    cleanup_temp_file(Path(raw_path))


async def stage_private_conversation_audio(
    *,
    upload: UploadFile,
    settings: Settings,
    client_duration_seconds: Optional[float] = None,
) -> tuple[Path, str, str, int, Optional[float]]:
    """
    Validate and stream-store a conversation audio file inside private backend storage.

    Returns (stored_path, original_filename, extension, size_bytes, wav_duration_seconds).
    Enforces size limits and the 15-minute (900s) diarization duration limit on WAV audio.
    """
    safe_name = sanitize_filename(upload.filename)
    ext = extract_and_validate_extension(safe_name, LIVE_AUDIO_EXTENSIONS)
    validate_content_type(upload.content_type)

    audio_dir = settings.resolved_conversation_audio_dir
    audio_dir.mkdir(parents=True, exist_ok=True)
    stored_path = audio_dir / f"{uuid.uuid4().hex}.{ext}"

    total_bytes = 0
    max_bytes = settings.max_upload_size_bytes

    try:
        with stored_path.open("wb") as buffer:
            while True:
                chunk = await upload.read(CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=f"Audio file exceeds the maximum allowed size of {settings.max_upload_size_mb} MB.",
                    )
                buffer.write(chunk)

        if total_bytes == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded audio file is empty.",
            )

        duration = _probe_wav_duration(stored_path) if ext == "wav" else None
        effective_duration = duration if duration is not None else client_duration_seconds
        if effective_duration is not None and effective_duration > settings.max_diarization_duration_seconds:
            limit_minutes = int(round(settings.max_diarization_duration_seconds / 60))
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=(
                    f"Audio recording exceeds the maximum {limit_minutes}-minute ({int(settings.max_diarization_duration_seconds)}s) "
                    "limit supported for multi-speaker diarization and word timestamps."
                ),
            )
        return stored_path, safe_name, ext, total_bytes, duration
    except Exception:
        cleanup_temp_file(stored_path)
        raise


def create_conversation_record(
    *,
    db: Session,
    user: User,
    title: Optional[str],
    source_filename: str,
    stored_path: Path,
    mime_type: str,
    file_size_bytes: int,
    duration_seconds: Optional[float],
    target_language: str,
    language_mode: str,
    auto_translate: bool,
    selected_model: str,
    idempotency_key: Optional[str],
) -> tuple[Conversation, bool]:
    """
    Create a persistent Conversation job row, or return existing row when idempotency_key matches.

    Returns (conversation, created_new).
    """
    clean_idem = (idempotency_key or "").strip()[:64] or None
    if clean_idem:
        existing = (
            db.query(Conversation)
            .filter(
                Conversation.user_id == user.id,
                Conversation.idempotency_key == clean_idem,
            )
            .first()
        )
        if existing is not None:
            cleanup_temp_file(stored_path)
            return existing, False

    target_code, _ = resolve_language_metadata(target_language)
    clean_target = target_code or (target_language or "en").strip().lower() or "en"

    clean_lang_mode = "auto"
    if language_mode and language_mode.strip().lower() != "auto":
        explicit_code, _ = resolve_language_metadata(language_mode)
        clean_lang_mode = explicit_code or language_mode.strip().lower()

    clean_title = (title or "").strip()[:255] or Path(source_filename).stem or "Untitled Conversation"

    conversation = Conversation(
        user_id=user.id,
        title=clean_title,
        source_filename=source_filename,
        audio_path=str(stored_path),
        audio_mime_type=mime_type,
        target_language=clean_target,
        language_mode=clean_lang_mode,
        auto_translate=bool(auto_translate),
        status="queued",
        current_stage="uploading",
        speaker_count=0,
        experimental_speaker_warning=False,
        duration_seconds=duration_seconds,
        file_size_bytes=file_size_bytes,
        selected_model=selected_model,
        idempotency_key=clean_idem,
    )
    db.add(conversation)
    db.commit()
    db.refresh(conversation)
    return conversation, True


def process_conversation_job(
    *,
    conversation_id: int,
    session_factory: sessionmaker[Session],
    settings: Settings,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> None:
    """Execute the multi-speaker transcription, language ID, and segment translation pipeline."""
    cid = get_correlation_id()
    with session_factory() as db:
        conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conversation:
            return

        if not conversation.audio_path or not Path(conversation.audio_path).exists():
            conversation.status = "failed"
            conversation.current_stage = "validating"
            conversation.error_message = "Stored conversation audio file could not be located."
            db.commit()
            return

        audio_path = Path(conversation.audio_path)
        ext = audio_path.suffix.lower().lstrip(".")
        mime_type = conversation.audio_mime_type or resolve_audio_mime_type(ext)
        file_size = conversation.file_size_bytes or audio_path.stat().st_size

        try:
            _update_stage(db, conversation, conv_status="processing", stage="validating")
            if conversation.duration_seconds is not None and (
                conversation.duration_seconds > settings.max_diarization_duration_seconds
            ):
                limit_minutes = int(round(settings.max_diarization_duration_seconds / 60))
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=(
                        f"Audio recording exceeds the maximum {limit_minutes}-minute "
                        f"({int(settings.max_diarization_duration_seconds)}s) limit for multi-speaker diarization."
                    ),
                )

            _update_stage(db, conversation, conv_status="processing", stage="detecting_speakers")
            conversation.error_message = None
            conversation.warning_message = None

            _update_stage(db, conversation, conv_status="processing", stage="transcribing")
            if conversation.selected_model == settings.effective_text_model:
                parsed_json, usage_data = generate_gemini_audio_json(
                    settings=settings,
                    model=conversation.selected_model,
                    audio_path=audio_path,
                    mime_type=mime_type,
                    file_size_bytes=file_size,
                    system_instruction=(
                        "You are a precise multilingual speech recognition engine. Transcribe the spoken audio verbatim "
                        "in native script and return JSON with `transcript_text`, `detected_language_code`, and "
                        "`segments` (`start`, `end`, `speaker`, `text`, `language_code`). Never fabricate speakers."
                    ),
                    prompt_text=(
                        f"Language hint: {conversation.language_mode}."
                        if conversation.language_mode and conversation.language_mode != "auto"
                        else "Detect spoken language automatically and preserve each speaker turn."
                    ),
                    operation="multilingual_conversation_flash",
                    client_factory=client_factory,
                )
                raw_segs = parsed_json.get("segments") or []
                extracted = ExtractedAudioResult(
                    text=str(parsed_json.get("transcript_text") or "").strip(),
                    language_code=parsed_json.get("detected_language_code"),
                    segments=raw_segs if isinstance(raw_segs, list) else [],
                    usage=usage_data,
                )
            else:
                extracted = generate_gemini_diarized_audio(
                    settings=settings,
                    model=conversation.selected_model,
                    audio_path=audio_path,
                    mime_type=mime_type,
                    file_size_bytes=file_size,
                    language_hint=conversation.language_mode,
                    operation="multilingual_conversation",
                    client_factory=client_factory,
                )

            _update_stage(db, conversation, conv_status="processing", stage="identifying_languages")
            parsed = parse_diarized_segments(
                extracted,
                settings=settings,
                explicit_language=None if conversation.language_mode == "auto" else conversation.language_mode,
                client_factory=client_factory,
            )

            _update_stage(db, conversation, conv_status="processing", stage="saving")
            # Clear prior speakers/segments in case this is a retry, preserving idempotency.
            db.query(ConversationSegment).filter(
                ConversationSegment.conversation_id == conversation.id
            ).delete(synchronize_session=False)
            db.query(ConversationSpeaker).filter(
                ConversationSpeaker.conversation_id == conversation.id
            ).delete(synchronize_session=False)
            db.flush()

            speaker_rows: dict[str, ConversationSpeaker] = {}
            for spk in parsed.speakers:
                row = ConversationSpeaker(
                    conversation_id=conversation.id,
                    speaker_label=spk.canonical_label,
                    display_name=spk.display_name,
                    color_hex=spk.color_hex,
                )
                db.add(row)
                db.flush()
                speaker_rows[spk.canonical_label] = row

            max_end_time: Optional[float] = None
            for seg in parsed.segments:
                speaker_row = speaker_rows[seg.speaker_label]
                seg_row = ConversationSegment(
                    conversation_id=conversation.id,
                    speaker_id=speaker_row.id,
                    sequence_number=seg.sequence_number,
                    start_time=seg.start_time,
                    end_time=seg.end_time,
                    detected_language=seg.detected_language,
                    detected_language_name=seg.detected_language_name,
                    original_text=seg.original_text,
                    confidence=seg.confidence,
                )
                db.add(seg_row)
                if seg.end_time is not None:
                    max_end_time = max(max_end_time or 0.0, seg.end_time)

            conversation.speaker_count = len(
                [s for s in parsed.speakers if s.speaker_key != "unattributed"]
            )
            conversation.experimental_speaker_warning = parsed.experimental_speaker_warning
            if conversation.duration_seconds is None and max_end_time is not None:
                conversation.duration_seconds = round(max_end_time, 2)
            db.commit()

            warnings: List[str] = []
            if parsed.warning_message:
                warnings.append(parsed.warning_message)

            if conversation.auto_translate:
                _update_stage(db, conversation, conv_status="processing", stage="translating")
                _, failed_count = translate_conversation_segments(
                    db=db,
                    conversation=conversation,
                    target_language=conversation.target_language,
                    settings=settings,
                    client_factory=client_factory,
                    force=True,
                )
                if failed_count > 0:
                    warnings.append(
                        f"Original transcription saved, but {failed_count} segment translation(s) failed "
                        "and can be retried individually."
                    )

            conversation.warning_message = " ".join(warnings) if warnings else None
            conversation.error_message = None
            conversation.status = "completed_with_warnings" if warnings else "completed"
            conversation.current_stage = "completed"
            db.commit()

            logger.info(
                "Processed multilingual conversation | cid=%s | conv_id=%s | speakers=%s | segments=%s | status=%s",
                cid,
                conversation.id,
                conversation.speaker_count,
                len(parsed.segments),
                conversation.status,
            )
        except HTTPException as exc:
            db.rollback()
            conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
            if conversation:
                conversation.status = "failed"
                conversation.error_message = str(exc.detail)
                db.commit()
            logger.warning(
                "Conversation processing failed | cid=%s | conv_id=%s | status=%s",
                cid,
                conversation_id,
                exc.status_code,
            )
        except Exception as exc:
            db.rollback()
            conversation = db.query(Conversation).filter(Conversation.id == conversation_id).first()
            if conversation:
                conversation.status = "failed"
                conversation.error_message = "An unexpected error occurred while processing the conversation."
                db.commit()
            logger.error(
                "Unexpected error in conversation job | cid=%s | conv_id=%s | err=%s",
                cid,
                conversation_id,
                type(exc).__name__,
            )


def get_owned_conversation(
    db: Session,
    *,
    user_id: int,
    conversation_id: int,
    load_details: bool = False,
) -> Conversation:
    """Fetch a conversation belonging strictly to user_id or raise HTTP 404."""
    query = db.query(Conversation)
    if load_details:
        query = query.options(
            joinedload(Conversation.speakers),
            joinedload(Conversation.segments).joinedload(ConversationSegment.translations),
            joinedload(Conversation.segments).joinedload(ConversationSegment.speaker),
        )
    conv = query.filter(Conversation.id == conversation_id, Conversation.user_id == user_id).first()
    if not conv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    return conv


def get_owned_speaker(db: Session, *, user_id: int, speaker_id: int) -> ConversationSpeaker:
    """Fetch a ConversationSpeaker owned by user_id or raise HTTP 404."""
    speaker = (
        db.query(ConversationSpeaker)
        .join(Conversation, Conversation.id == ConversationSpeaker.conversation_id)
        .filter(ConversationSpeaker.id == speaker_id, Conversation.user_id == user_id)
        .first()
    )
    if not speaker:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Speaker not found.",
        )
    return speaker


def get_owned_segment(db: Session, *, user_id: int, segment_id: int) -> ConversationSegment:
    """Fetch a ConversationSegment owned by user_id or raise HTTP 404."""
    segment = (
        db.query(ConversationSegment)
        .options(
            joinedload(ConversationSegment.speaker),
            joinedload(ConversationSegment.translations),
        )
        .join(Conversation, Conversation.id == ConversationSegment.conversation_id)
        .filter(ConversationSegment.id == segment_id, Conversation.user_id == user_id)
        .first()
    )
    if not segment:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation segment not found.",
        )
    return segment


def _to_segment_response(seg: ConversationSegment) -> ConversationSegmentResponse:
    speaker_label = seg.speaker.speaker_label if seg.speaker else UNATTRIBUTED_LABEL
    speaker_display_name = seg.speaker.display_name if seg.speaker else UNATTRIBUTED_LABEL
    speaker_color = seg.speaker.color_hex if seg.speaker else "#64748b"

    romanized_text: Optional[str] = None
    filtered_translations: List[SegmentTranslationResponse] = []
    for tr in (seg.translations or []):
        lang_code = (tr.target_language or "").strip().lower()
        if lang_code == "roman":
            if tr.translated_text and tr.translated_text.strip():
                romanized_text = tr.translated_text.strip()
            continue
        filtered_translations.append(
            SegmentTranslationResponse(
                id=tr.id,
                segment_id=tr.segment_id,
                target_language=tr.target_language,
                target_language_name=tr.target_language_name,
                translated_text=tr.translated_text,
                translation_status=tr.translation_status,
                model_used=tr.model_used,
                created_at=tr.created_at,
                updated_at=tr.updated_at,
            )
        )

    return ConversationSegmentResponse(
        id=seg.id,
        conversation_id=seg.conversation_id,
        speaker_id=seg.speaker_id,
        speaker_key=speaker_label_to_key(speaker_label),
        speaker_label=speaker_label,
        speaker_display_name=speaker_display_name,
        speaker_color=speaker_color,
        sequence_number=seg.sequence_number,
        start_time=seg.start_time,
        end_time=seg.end_time,
        detected_language=seg.detected_language,
        detected_language_name=seg.detected_language_name,
        original_text=seg.original_text,
        romanized_text=romanized_text,
        confidence=seg.confidence,
        translations=filtered_translations,
        created_at=seg.created_at,
        updated_at=seg.updated_at,
    )


def to_conversation_summary(conv: Conversation, segment_count: Optional[int] = None) -> ConversationSummaryResponse:
    seg_total = segment_count if segment_count is not None else len(conv.segments or [])
    return ConversationSummaryResponse(
        id=conv.id,
        user_id=conv.user_id,
        title=conv.title,
        source_filename=conv.source_filename,
        target_language=conv.target_language,
        language_mode=conv.language_mode,
        auto_translate=conv.auto_translate,
        status=conv.status,
        current_stage=conv.current_stage,
        speaker_count=conv.speaker_count,
        segment_count=seg_total,
        experimental_speaker_warning=conv.experimental_speaker_warning,
        duration_seconds=conv.duration_seconds,
        file_size_bytes=conv.file_size_bytes,
        selected_model=conv.selected_model,
        warning_message=conv.warning_message,
        error_message=conv.error_message,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


def to_conversation_detail(conv: Conversation) -> ConversationDetailResponse:
    ordered_segments = sorted(conv.segments or [], key=lambda s: s.sequence_number)
    speaker_stats: dict[int, dict[str, Any]] = {}
    for seg in ordered_segments:
        bucket = speaker_stats.setdefault(
            seg.speaker_id,
            {"count": 0, "duration": 0.0, "has_duration": False, "langs": []},
        )
        bucket["count"] += 1
        if seg.start_time is not None and seg.end_time is not None and seg.end_time >= seg.start_time:
            bucket["duration"] += seg.end_time - seg.start_time
            bucket["has_duration"] = True
        if seg.detected_language and seg.detected_language not in bucket["langs"]:
            bucket["langs"].append(seg.detected_language)

    speakers_resp = []
    for spk in sorted(conv.speakers or [], key=lambda s: s.id):
        st = speaker_stats.get(spk.id, {"count": 0, "duration": 0.0, "has_duration": False, "langs": []})
        speakers_resp.append(
            ConversationSpeakerResponse(
                id=spk.id,
                conversation_id=spk.conversation_id,
                speaker_key=speaker_label_to_key(spk.speaker_label),
                speaker_label=spk.speaker_label,
                display_name=spk.display_name,
                color_hex=spk.color_hex,
                preferred_language=spk.preferred_language,
                segment_count=st["count"],
                total_duration_seconds=round(st["duration"], 2) if st["has_duration"] else None,
                detected_languages=st["langs"],
                created_at=spk.created_at,
            )
        )

    attributed_speakers = [s for s in speakers_resp if s.speaker_key != "unattributed"]
    speaker_attribution_missing = any(s.speaker_key == "unattributed" for s in speakers_resp) or (
        bool(ordered_segments) and len(attributed_speakers) == 0
    )
    if speaker_attribution_missing:
        diarization_status = "unattributed"
    elif len(attributed_speakers) >= 2:
        diarization_status = "diarized"
    elif len(attributed_speakers) == 1:
        diarization_status = "single_speaker"
    else:
        diarization_status = "unattributed"

    has_timestamps = any(
        seg.start_time is not None and seg.end_time is not None for seg in ordered_segments
    )
    audio_available = bool(conv.audio_path and Path(conv.audio_path).is_file())

    return ConversationDetailResponse(
        id=conv.id,
        user_id=conv.user_id,
        title=conv.title,
        source_filename=conv.source_filename,
        target_language=conv.target_language,
        language_mode=conv.language_mode,
        auto_translate=conv.auto_translate,
        status=conv.status,
        current_stage=conv.current_stage,
        speaker_count=conv.speaker_count,
        segment_count=len(ordered_segments),
        experimental_speaker_warning=conv.experimental_speaker_warning,
        duration_seconds=conv.duration_seconds,
        file_size_bytes=conv.file_size_bytes,
        selected_model=conv.selected_model,
        warning_message=conv.warning_message,
        error_message=conv.error_message,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        has_timestamps=has_timestamps,
        audio_available=audio_available,
        diarization_status=diarization_status,
        speaker_attribution_missing=speaker_attribution_missing,
        speakers=speakers_resp,
        segments=[_to_segment_response(seg) for seg in ordered_segments],
    )


def to_conversation_status(conv: Conversation) -> ConversationStatusResponse:
    return ConversationStatusResponse(
        id=conv.id,
        status=conv.status,
        current_stage=conv.current_stage,
        stage_index=_safe_stage_index(conv.current_stage),
        total_stages=len(CONVERSATION_PIPELINE_STAGES),
        speaker_count=conv.speaker_count,
        experimental_speaker_warning=conv.experimental_speaker_warning,
        warning_message=conv.warning_message,
        error_message=conv.error_message,
        updated_at=conv.updated_at,
    )


def list_user_conversations(db: Session, *, user_id: int) -> tuple[ConversationStatsResponse, List[ConversationSummaryResponse]]:
    rows = (
        db.query(Conversation)
        .filter(Conversation.user_id == user_id)
        .order_by(Conversation.created_at.desc(), Conversation.id.desc())
        .all()
    )
    conv_ids = [c.id for c in rows]
    seg_counts: dict[int, int] = {}
    if conv_ids:
        for cid_val, cnt in (
            db.query(ConversationSegment.conversation_id, func.count(ConversationSegment.id))
            .filter(ConversationSegment.conversation_id.in_(conv_ids))
            .group_by(ConversationSegment.conversation_id)
            .all()
        ):
            seg_counts[cid_val] = int(cnt)

    processed = sum(1 for c in rows if c.status in {"completed", "completed_with_warnings"})
    total_speakers = sum(c.speaker_count for c in rows if c.status in {"completed", "completed_with_warnings"})
    stats = ConversationStatsResponse(
        total_recordings=len(rows),
        processed_conversations=processed,
        total_speakers_detected=total_speakers,
    )
    return stats, [to_conversation_summary(c, seg_counts.get(c.id, 0)) for c in rows]


def delete_user_conversation(db: Session, *, user_id: int, conversation_id: int) -> None:
    conv = get_owned_conversation(db, user_id=user_id, conversation_id=conversation_id)
    audio_path = conv.audio_path
    db.delete(conv)
    db.commit()
    _delete_audio_file_if_present(audio_path)


def update_speaker_record(
    db: Session,
    *,
    user_id: int,
    speaker_id: int,
    display_name: str,
    preferred_language: Optional[str],
) -> ConversationSpeakerResponse:
    speaker = get_owned_speaker(db, user_id=user_id, speaker_id=speaker_id)
    speaker.display_name = display_name.strip()
    if preferred_language is not None:
        code, _ = resolve_language_metadata(preferred_language)
        speaker.preferred_language = code or (preferred_language.strip().lower() or None)
    db.commit()
    db.refresh(speaker)

    segs = (
        db.query(ConversationSegment)
        .filter(ConversationSegment.speaker_id == speaker.id)
        .all()
    )
    has_dur = False
    dur = 0.0
    langs: List[str] = []
    for seg in segs:
        if seg.start_time is not None and seg.end_time is not None and seg.end_time >= seg.start_time:
            dur += seg.end_time - seg.start_time
            has_dur = True
        if seg.detected_language and seg.detected_language not in langs:
            langs.append(seg.detected_language)

    return ConversationSpeakerResponse(
        id=speaker.id,
        conversation_id=speaker.conversation_id,
        speaker_key=speaker_label_to_key(speaker.speaker_label),
        speaker_label=speaker.speaker_label,
        display_name=speaker.display_name,
        color_hex=speaker.color_hex,
        preferred_language=speaker.preferred_language,
        segment_count=len(segs),
        total_duration_seconds=round(dur, 2) if has_dur else None,
        detected_languages=langs,
        created_at=speaker.created_at,
    )


def update_segment_record(
    db: Session,
    *,
    user_id: int,
    segment_id: int,
    original_text: Optional[str],
    speaker_id: Optional[int],
) -> ConversationSegmentResponse:
    segment = get_owned_segment(db, user_id=user_id, segment_id=segment_id)
    if speaker_id is not None:
        target_speaker = (
            db.query(ConversationSpeaker)
            .filter(
                ConversationSpeaker.id == speaker_id,
                ConversationSpeaker.conversation_id == segment.conversation_id,
            )
            .first()
        )
        if not target_speaker:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target speaker does not belong to this conversation.",
            )
        segment.speaker_id = target_speaker.id

    if original_text is not None:
        segment.original_text = original_text.strip()

    db.commit()
    db.expire_all()
    refreshed = get_owned_segment(db, user_id=user_id, segment_id=segment_id)
    return _to_segment_response(refreshed)


def update_segment_language_record(
    db: Session,
    *,
    user_id: int,
    segment_id: int,
    language: str,
) -> ConversationSegmentResponse:
    segment = get_owned_segment(db, user_id=user_id, segment_id=segment_id)
    iso_code, lang_name = resolve_language_metadata(language)
    if not iso_code or not (iso_code.isalpha() and 2 <= len(iso_code) <= 3):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported language identifier '{language}'. Supply a valid 2-3 letter ISO language code or supported language name.",
        )
    segment.detected_language = iso_code
    segment.detected_language_name = lang_name
    db.commit()
    db.expire_all()
    refreshed = get_owned_segment(db, user_id=user_id, segment_id=segment_id)
    return _to_segment_response(refreshed)


def translate_single_owned_segment(
    db: Session,
    *,
    user_id: int,
    segment_id: int,
    target_language: str,
    settings: Settings,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> ConversationSegmentResponse:
    segment = get_owned_segment(db, user_id=user_id, segment_id=segment_id)
    translate_single_segment(
        db=db,
        segment=segment,
        target_language=target_language,
        settings=settings,
        client_factory=client_factory,
    )
    db.expire_all()
    refreshed = get_owned_segment(db, user_id=user_id, segment_id=segment_id)
    return _to_segment_response(refreshed)


def translate_all_owned_conversation_segments(
    db: Session,
    *,
    user_id: int,
    conversation_id: int,
    target_language: str,
    force: bool,
    settings: Settings,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> ConversationDetailResponse:
    conv = get_owned_conversation(db, user_id=user_id, conversation_id=conversation_id, load_details=True)
    target_code, _ = resolve_language_metadata(target_language)
    clean_target = target_code or target_language.strip().lower()
    conv.target_language = clean_target
    _, failed_count = translate_conversation_segments(
        db=db,
        conversation=conv,
        target_language=clean_target,
        settings=settings,
        client_factory=client_factory,
        force=force,
    )
    if failed_count > 0:
        conv.status = "completed_with_warnings"
        conv.warning_message = f"{failed_count} segment translation(s) failed and can be retried."
    else:
        conv.status = "completed"
        if conv.experimental_speaker_warning:
            conv.warning_message = (
                f"Detected {conv.speaker_count} speakers. Attribution involving 3 or more speakers "
                "is experimental; review speaker labels and rename or reassign segments if needed."
            )
        else:
            conv.warning_message = None
    db.commit()
    db.expire_all()
    return to_conversation_detail(
        get_owned_conversation(db, user_id=user_id, conversation_id=conversation_id, load_details=True)
    )


def _romanize_segment_row(
    *,
    db: Session,
    segment: ConversationSegment,
    language_override: Optional[str],
    settings: Settings,
    client_factory: GeminiClientFactory,
) -> SegmentTranslation:
    """Transliterate one segment into readable Latin script without changing meaning."""
    raw_lang = (language_override or segment.detected_language or "").strip()
    resolved_code, resolved_name = resolve_language_metadata(raw_lang) if raw_lang else (None, None)
    clean_code = (resolved_code or raw_lang.lower()).strip()
    model_used = settings.effective_text_model

    if clean_code in ROMANIZATION_LANGUAGE_SPECS:
        result = transliterate_to_roman(
            text=segment.original_text,
            language=clean_code,
            settings=settings,
            client_factory=client_factory,
        )
        romanized = (result.romanized_text or "").strip() or segment.original_text
        tr_status = "completed"
    elif segment.original_text.isascii() or clean_code in {"en", "es", "fr", "de", "it", "pt", "nl"}:
        romanized = segment.original_text.strip()
        tr_status = "same_script"
    else:
        lang_hint = resolved_name or clean_code or "the spoken language"
        system_instruction = (
            f"You are an expert phonetic transliterator. Transliterate this {lang_hint} spoken utterance "
            "into natural, easy-to-read Latin script (English alphabet). Do NOT translate into English meaning; "
            "preserve exact spoken words phonetically, speaker names, and numbers. "
            "Return ONLY the Romanized text."
        )
        romanized = generate_gemini_text(
            settings=settings,
            model=model_used,
            system_instruction=system_instruction,
            user_prompt=segment.original_text,
            temperature=0.05,
            operation="segment_romanization",
            client_factory=client_factory,
        ).strip()
        if not romanized:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail="Gemini returned an empty Romanized script output.",
            )
        tr_status = "completed"

    row = _upsert_translation_row(
        db=db,
        segment_id=segment.id,
        target_code="roman",
        target_name="Romanized Script",
        translated_text=romanized,
        translation_status=tr_status,
        model_used=model_used,
    )
    db.commit()
    db.refresh(row)
    return row


def romanize_single_owned_segment(
    db: Session,
    *,
    user_id: int,
    segment_id: int,
    language: Optional[str],
    settings: Settings,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> ConversationSegmentResponse:
    segment = get_owned_segment(db, user_id=user_id, segment_id=segment_id)
    _romanize_segment_row(
        db=db,
        segment=segment,
        language_override=language,
        settings=settings,
        client_factory=client_factory,
    )
    db.expire_all()
    refreshed = get_owned_segment(db, user_id=user_id, segment_id=segment_id)
    return _to_segment_response(refreshed)


def romanize_all_owned_conversation_segments(
    db: Session,
    *,
    user_id: int,
    conversation_id: int,
    force: bool,
    settings: Settings,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> ConversationDetailResponse:
    conv = get_owned_conversation(db, user_id=user_id, conversation_id=conversation_id, load_details=True)
    ordered_segments = sorted(conv.segments or [], key=lambda s: s.sequence_number)
    if not ordered_segments:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Conversation does not contain transcribed segments to Romanize yet.",
        )

    for seg in ordered_segments:
        existing_roman = next(
            (tr for tr in (seg.translations or []) if (tr.target_language or "").strip().lower() == "roman"),
            None,
        )
        if existing_roman and existing_roman.translated_text and not force:
            continue
        _romanize_segment_row(
            db=db,
            segment=seg,
            language_override=None,
            settings=settings,
            client_factory=client_factory,
        )

    db.expire_all()
    return to_conversation_detail(
        get_owned_conversation(db, user_id=user_id, conversation_id=conversation_id, load_details=True)
    )
