"""PostgreSQL ORM models for VoiceText AI."""

from datetime import datetime
from typing import Any, List, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from database.db import Base


class User(Base):
    """Registered user account and preferences."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    preferred_language: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)
    theme_preference: Mapped[str] = mapped_column(String(32), default="dark-navy", nullable=False)
    default_model: Mapped[str] = mapped_column(String(64), default="gemini-3.5-transcribe", nullable=False)
    token_version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    transcriptions: Mapped[List["Transcription"]] = relationship(
        "Transcription",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    usage_statistics: Mapped[Optional["UsageStatistic"]] = relationship(
        "UsageStatistic",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    conversations: Mapped[List["Conversation"]] = relationship(
        "Conversation",
        back_populates="user",
        cascade="all, delete-orphan",
    )


class Transcription(Base):
    """Persisted transcript metadata and text (raw audio is never stored permanently)."""

    __tablename__ = "transcriptions"
    __table_args__ = (
        CheckConstraint("audio_duration IS NULL OR audio_duration >= 0", name="ck_audio_duration_nonneg"),
        Index("ix_transcriptions_user_created", "user_id", "created_at"),
        Index("ix_transcriptions_user_language", "user_id", "detected_language"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    transcript_text: Mapped[str] = mapped_column(Text, nullable=False)
    detected_language: Mapped[Optional[str]] = mapped_column(String(16), index=True, nullable=True)
    selected_model: Mapped[str] = mapped_column(String(64), nullable=False)
    audio_duration: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    processing_status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
        nullable=False,
    )

    user: Mapped["User"] = relationship("User", back_populates="transcriptions")
    metadata_entry: Mapped[Optional["TranscriptionMetadata"]] = relationship(
        "TranscriptionMetadata",
        back_populates="transcription",
        uselist=False,
        cascade="all, delete-orphan",
    )


class TranscriptionMetadata(Base):
    """Extended AI metadata, segments, summaries, keywords, and translations."""

    __tablename__ = "transcription_metadata"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    transcription_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("transcriptions.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    language_source: Mapped[str] = mapped_column(String(32), default="auto-detected", nullable=False)
    detected_language_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    transcription_mode: Mapped[str] = mapped_column(String(40), default="online_batch", nullable=False)
    file_size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    segments_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    summary_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    keywords_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    translated_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    translated_language: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    romanized_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    transcription: Mapped["Transcription"] = relationship(
        "Transcription",
        back_populates="metadata_entry",
    )


class UsageStatistic(Base):
    """Aggregated per-user transcription usage counters."""

    __tablename__ = "usage_statistics"
    __table_args__ = (
        CheckConstraint("total_transcriptions >= 0", name="ck_usage_total_transcriptions_nonneg"),
        CheckConstraint("total_audio_seconds >= 0", name="ck_usage_total_audio_nonneg"),
        CheckConstraint("total_words >= 0", name="ck_usage_total_words_nonneg"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    total_transcriptions: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_audio_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_words: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_transcription_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship("User", back_populates="usage_statistics")


class Conversation(Base):
    """Multi-speaker multilingual audio conversation owned by a user."""

    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint("duration_seconds IS NULL OR duration_seconds >= 0", name="ck_conv_duration_nonneg"),
        CheckConstraint("speaker_count >= 0", name="ck_conv_speaker_count_nonneg"),
        Index("ix_conversations_user_created", "user_id", "created_at"),
        Index("ix_conversations_user_idempotency", "user_id", "idempotency_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    source_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    audio_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    audio_mime_type: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    target_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    language_mode: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)
    auto_translate: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True, nullable=False)
    current_stage: Mapped[str] = mapped_column(String(64), default="uploading", nullable=False)
    speaker_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    experimental_speaker_warning: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    file_size_bytes: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    selected_model: Mapped[str] = mapped_column(String(64), default="gemini-3.5-transcribe", nullable=False)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    warning_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship("User", back_populates="conversations")
    speakers: Mapped[List["ConversationSpeaker"]] = relationship(
        "ConversationSpeaker",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ConversationSpeaker.id",
    )
    segments: Mapped[List["ConversationSegment"]] = relationship(
        "ConversationSegment",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ConversationSegment.sequence_number",
    )


class ConversationSpeaker(Base):
    """Consistent speaker identity detected within a conversation."""

    __tablename__ = "conversation_speakers"
    __table_args__ = (
        UniqueConstraint("conversation_id", "speaker_label", name="uq_conv_speaker_label"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    conversation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    speaker_label: Mapped[str] = mapped_column(String(64), nullable=False)
    display_name: Mapped[str] = mapped_column(String(100), nullable=False)
    color_hex: Mapped[str] = mapped_column(String(16), default="#7c3aed", nullable=False)
    preferred_language: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    conversation: Mapped["Conversation"] = relationship("Conversation", back_populates="speakers")
    segments: Mapped[List["ConversationSegment"]] = relationship(
        "ConversationSegment",
        back_populates="speaker",
    )


class ConversationSegment(Base):
    """Chronologically ordered speaker utterance inside a conversation."""

    __tablename__ = "conversation_segments"
    __table_args__ = (
        UniqueConstraint("conversation_id", "sequence_number", name="uq_conv_segment_seq"),
        Index("ix_conv_segments_conv_seq", "conversation_id", "sequence_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    conversation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("conversations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    speaker_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("conversation_speakers.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    end_time: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    detected_language: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    detected_language_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    conversation: Mapped["Conversation"] = relationship("Conversation", back_populates="segments")
    speaker: Mapped["ConversationSpeaker"] = relationship("ConversationSpeaker", back_populates="segments")
    translations: Mapped[List["SegmentTranslation"]] = relationship(
        "SegmentTranslation",
        back_populates="segment",
        cascade="all, delete-orphan",
        order_by="SegmentTranslation.id",
    )


class SegmentTranslation(Base):
    """Target-language translation associated with a single conversation segment."""

    __tablename__ = "segment_translations"
    __table_args__ = (
        UniqueConstraint("segment_id", "target_language", name="uq_segment_target_lang"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    segment_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("conversation_segments.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    target_language: Mapped[str] = mapped_column(String(16), nullable=False)
    target_language_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    translated_text: Mapped[str] = mapped_column(Text, nullable=False)
    translation_status: Mapped[str] = mapped_column(String(32), default="completed", nullable=False)
    model_used: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    segment: Mapped["ConversationSegment"] = relationship("ConversationSegment", back_populates="translations")
