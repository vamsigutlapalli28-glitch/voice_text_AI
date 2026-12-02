"""Database persistence and query service for user transcriptions and dashboard stats."""

from datetime import date, datetime, time, timezone
from typing import Dict, List, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from database.models import Transcription, TranscriptionMetadata, UsageStatistic, User
from schemas.dashboard import (
    DailyActivityItem,
    DashboardStatsResponse,
    LanguageStatItem,
    ModelUsageItem,
    RecentTranscriptionItem,
)
from schemas.transcription import TranscriptSegment, TranscriptionRecordDetail, TranscriptionResponse
from services.language_service import resolve_language_metadata


def _word_count(text: str) -> int:
    return len((text or "").split())


def ensure_usage_statistics(db: Session, user_id: int) -> UsageStatistic:
    """Return existing UsageStatistic row for user or create one."""
    stats = db.query(UsageStatistic).filter(UsageStatistic.user_id == user_id).first()
    if not stats:
        stats = UsageStatistic(
            user_id=user_id,
            total_transcriptions=0,
            total_audio_seconds=0.0,
            total_words=0,
        )
        db.add(stats)
        db.flush()
    return stats


def save_user_transcription(
    db: Session,
    user: User,
    result: TranscriptionResponse,
) -> Transcription:
    """Persist a completed transcription, its metadata, and update user usage stats."""
    record = Transcription(
        user_id=user.id,
        filename=result.filename,
        transcript_text=result.transcript_text,
        detected_language=result.detected_language,
        selected_model=result.selected_model,
        audio_duration=result.audio_duration_seconds,
        processing_status=result.processing_status,
    )
    db.add(record)
    db.flush()

    segments_payload = [seg.model_dump() for seg in result.segments] if result.segments else []
    meta = TranscriptionMetadata(
        transcription_id=record.id,
        language_source=result.language_source,
        detected_language_name=result.detected_language_name,
        confidence=result.confidence,
        transcription_mode=result.transcription_mode,
        file_size_bytes=result.file_size_bytes,
        segments_json=segments_payload,
    )
    db.add(meta)

    stats = ensure_usage_statistics(db, user.id)
    stats.total_transcriptions += 1
    stats.total_audio_seconds = round(
        stats.total_audio_seconds + (result.audio_duration_seconds or 0.0),
        2,
    )
    stats.total_words += _word_count(result.transcript_text)
    stats.last_transcription_at = datetime.now(timezone.utc)

    db.commit()
    db.refresh(record)
    return record


def to_transcription_detail(record: Transcription) -> TranscriptionRecordDetail:
    """Map ORM Transcription + TranscriptionMetadata to API schema."""
    meta = record.metadata_entry
    raw_segments = (meta.segments_json if meta else None) or []
    segments = [TranscriptSegment(**seg) for seg in raw_segments if isinstance(seg, dict)]
    raw_keywords = (meta.keywords_json if meta else None) or []

    _, fallback_lang_name = resolve_language_metadata(record.detected_language)

    return TranscriptionRecordDetail(
        id=record.id,
        user_id=record.user_id,
        filename=record.filename,
        transcript_text=record.transcript_text,
        detected_language=record.detected_language,
        detected_language_name=(meta.detected_language_name if meta else None) or fallback_lang_name,
        language_source=meta.language_source if meta else "auto-detected",
        confidence=meta.confidence if meta else None,
        selected_model=record.selected_model,
        audio_duration=record.audio_duration,
        processing_status=record.processing_status,
        transcription_mode=meta.transcription_mode if meta else "online_batch",
        file_size_bytes=meta.file_size_bytes if meta else None,
        segments=segments,
        summary_text=meta.summary_text if meta else None,
        keywords=list(raw_keywords),
        translated_text=meta.translated_text if meta else None,
        translated_language=meta.translated_language if meta else None,
        romanized_text=meta.romanized_text if meta else None,
        created_at=record.created_at,
    )


def list_user_transcriptions(
    db: Session,
    user_id: int,
    search: Optional[str] = None,
    language: Optional[str] = None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    limit: int = 20,
    offset: int = 0,
) -> tuple[int, List[TranscriptionRecordDetail]]:
    """Query user-owned transcriptions with optional search, language, and date filters."""
    query = (
        db.query(Transcription)
        .options(joinedload(Transcription.metadata_entry))
        .filter(Transcription.user_id == user_id)
    )

    if search and search.strip():
        pattern = f"%{search.strip()}%"
        query = query.filter(
            or_(
                Transcription.filename.ilike(pattern),
                Transcription.transcript_text.ilike(pattern),
            )
        )

    if language and language.strip() and language.strip().lower() != "all":
        lang_code, _ = resolve_language_metadata(language)
        if lang_code:
            query = query.filter(Transcription.detected_language == lang_code)

    if date_from is not None:
        start_dt = datetime.combine(date_from, time.min, tzinfo=timezone.utc)
        query = query.filter(Transcription.created_at >= start_dt)

    if date_to is not None:
        end_dt = datetime.combine(date_to, time.max, tzinfo=timezone.utc)
        query = query.filter(Transcription.created_at <= end_dt)

    total = query.count()
    rows = (
        query.order_by(Transcription.created_at.desc(), Transcription.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return total, [to_transcription_detail(row) for row in rows]


def get_user_transcription_by_id(
    db: Session,
    user_id: int,
    transcription_id: int,
) -> Optional[Transcription]:
    """Fetch a transcription only if it belongs to user_id."""
    return (
        db.query(Transcription)
        .options(joinedload(Transcription.metadata_entry))
        .filter(
            Transcription.id == transcription_id,
            Transcription.user_id == user_id,
        )
        .first()
    )


def delete_user_transcription(
    db: Session,
    user_id: int,
    transcription_id: int,
) -> bool:
    """Delete a user-owned transcription and reconcile usage statistics."""
    record = get_user_transcription_by_id(db, user_id, transcription_id)
    if not record:
        return False

    duration = record.audio_duration or 0.0
    words = _word_count(record.transcript_text)

    db.delete(record)
    stats = db.query(UsageStatistic).filter(UsageStatistic.user_id == user_id).first()
    if stats:
        stats.total_transcriptions = max(0, stats.total_transcriptions - 1)
        stats.total_audio_seconds = max(0.0, round(stats.total_audio_seconds - duration, 2))
        stats.total_words = max(0, stats.total_words - words)

    db.commit()
    return True


def get_user_dashboard_stats(db: Session, user_id: int) -> DashboardStatsResponse:
    """Aggregate real dashboard metrics, language stats, and recent activity for user."""
    records = (
        db.query(Transcription)
        .options(joinedload(Transcription.metadata_entry))
        .filter(Transcription.user_id == user_id)
        .order_by(Transcription.created_at.desc(), Transcription.id.desc())
        .all()
    )

    durations = [float(r.audio_duration) for r in records if r.audio_duration is not None]
    total_transcriptions = len(records)
    total_audio_seconds = round(sum(durations), 2)
    average_audio_seconds = round(total_audio_seconds / len(durations), 2) if durations else 0.0
    longest_audio_seconds = round(max(durations), 2) if durations else 0.0
    total_words = sum(_word_count(r.transcript_text) for r in records)

    lang_counts: Dict[str, Dict[str, object]] = {}
    model_counts: Dict[str, Dict[str, float | int]] = {}
    daily_buckets: Dict[str, Dict[str, float | int]] = {}

    for rec in records:
        code = (rec.detected_language or "unknown").lower()
        meta_name = rec.metadata_entry.detected_language_name if rec.metadata_entry else None
        _, resolved_name = resolve_language_metadata(code)
        name = meta_name or resolved_name or "Unknown"
        if code not in lang_counts:
            lang_counts[code] = {"name": name, "count": 0}
        lang_counts[code]["count"] = int(lang_counts[code]["count"]) + 1

        model_key = rec.selected_model or "unknown"
        if model_key not in model_counts:
            model_counts[model_key] = {"count": 0, "seconds": 0.0}
        model_counts[model_key]["count"] = int(model_counts[model_key]["count"]) + 1
        model_counts[model_key]["seconds"] = round(
            float(model_counts[model_key]["seconds"]) + (rec.audio_duration or 0.0),
            2,
        )

        day_key = rec.created_at.date().isoformat() if rec.created_at else "unknown"
        if day_key not in daily_buckets:
            daily_buckets[day_key] = {"count": 0, "seconds": 0.0}
        daily_buckets[day_key]["count"] = int(daily_buckets[day_key]["count"]) + 1
        daily_buckets[day_key]["seconds"] = round(
            float(daily_buckets[day_key]["seconds"]) + (rec.audio_duration or 0.0),
            2,
        )

    language_stats = sorted(
        [
            LanguageStatItem(
                language_code=code,
                language_name=str(info["name"]),
                count=int(info["count"]),
                percent=round((int(info["count"]) / total_transcriptions) * 100)
                if total_transcriptions
                else 0,
            )
            for code, info in lang_counts.items()
        ],
        key=lambda item: item.count,
        reverse=True,
    )

    model_usage = sorted(
        [
            ModelUsageItem(
                model=model_name,
                count=int(info["count"]),
                total_audio_seconds=float(info["seconds"]),
            )
            for model_name, info in model_counts.items()
        ],
        key=lambda item: item.count,
        reverse=True,
    )

    daily_activity = [
        DailyActivityItem(
            date=day,
            transcriptions=int(daily_buckets[day]["count"]),
            audio_seconds=float(daily_buckets[day]["seconds"]),
        )
        for day in sorted(daily_buckets.keys(), reverse=True)[:7]
    ]

    recent_items: List[RecentTranscriptionItem] = []
    for rec in records[:6]:
        meta_name = rec.metadata_entry.detected_language_name if rec.metadata_entry else None
        _, resolved_name = resolve_language_metadata(rec.detected_language)
        preview = rec.transcript_text[:160] + ("..." if len(rec.transcript_text) > 160 else "")
        recent_items.append(
            RecentTranscriptionItem(
                id=rec.id,
                filename=rec.filename,
                transcript_preview=preview,
                detected_language=rec.detected_language,
                detected_language_name=meta_name or resolved_name,
                selected_model=rec.selected_model,
                audio_duration=rec.audio_duration,
                created_at=rec.created_at,
            )
        )

    return DashboardStatsResponse(
        total_transcriptions=total_transcriptions,
        total_audio_seconds=total_audio_seconds,
        average_audio_seconds=average_audio_seconds,
        longest_audio_seconds=longest_audio_seconds,
        total_words=total_words,
        language_count=len(language_stats),
        language_stats=language_stats,
        model_usage=model_usage,
        daily_activity=daily_activity,
        recent_transcriptions=recent_items,
    )
