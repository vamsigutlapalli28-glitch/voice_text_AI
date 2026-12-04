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
    role: Mapped[str] = mapped_column(String(24), default="doctor", index=True, nullable=False)
    specialty: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(32), index=True, nullable=True)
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
    voice_profile: Mapped[Optional["DoctorVoiceProfile"]] = relationship(
        "DoctorVoiceProfile",
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    created_consultations: Mapped[List["Consultation"]] = relationship(
        "Consultation",
        back_populates="created_by",
        foreign_keys="Consultation.created_by_user_id",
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


class Patient(Base):
    """Registered patient profile linked to consultations (and optionally a portal user account)."""

    __tablename__ = "patients"
    __table_args__ = (
        Index("ix_patients_name_phone", "full_name", "phone"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    created_by_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    linked_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    full_name: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    patient_code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    phone: Mapped[Optional[str]] = mapped_column(String(32), index=True, nullable=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), index=True, nullable=True)
    date_of_birth: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    gender: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    preferred_language: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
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

    consultations: Mapped[List["Consultation"]] = relationship(
        "Consultation",
        back_populates="patient",
        order_by="Consultation.created_at.desc()",
    )


class DoctorVoiceProfile(Base):
    """Encrypted SpeechBrain ECAPA-TDNN voiceprint vector for an authenticated doctor."""

    __tablename__ = "doctor_voice_profiles"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        unique=True,
        index=True,
        nullable=False,
    )
    encrypted_embedding: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_dim: Mapped[int] = mapped_column(Integer, default=192, nullable=False)
    model_name: Mapped[str] = mapped_column(String(128), default="speechbrain/spkrec-ecapa-voxceleb", nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), default="ecapa-voxceleb-v1", nullable=False)
    sample_rate: Mapped[int] = mapped_column(Integer, default=16000, nullable=False)
    duration_seconds: Mapped[float] = mapped_column(Float, nullable=False)
    snr_db: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    rms_level: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    quality_score: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    consent_given: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    consent_version: Mapped[str] = mapped_column(String(32), default="v1.0", nullable=False)
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", index=True, nullable=False)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship("User", back_populates="voice_profile")


class Consultation(Base):
    """Doctor-patient consultation session with review lifecycle, versioning, and patient access state."""

    __tablename__ = "consultations"
    __table_args__ = (
        CheckConstraint("duration_seconds IS NULL OR duration_seconds >= 0", name="ck_consult_duration_nonneg"),
        Index("ix_consultations_creator_created", "created_by_user_id", "created_at"),
        Index("ix_consultations_patient_status", "patient_id", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    consultation_code: Mapped[str] = mapped_column(String(32), unique=True, index=True, nullable=False)
    patient_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("patients.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    created_by_user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    conversation_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("conversations.id", ondelete="SET NULL"),
        nullable=True,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    chief_complaint: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    target_language: Mapped[str] = mapped_column(String(16), default="en", nullable=False)
    language_mode: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)
    selected_model: Mapped[str] = mapped_column(String(64), default="gemini-3.5-transcribe", nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="recording", index=True, nullable=False)
    current_stage: Mapped[str] = mapped_column(String(64), default="recording", nullable=False)
    recording_started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    recording_ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    audio_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    audio_deleted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    audio_retention_policy: Mapped[str] = mapped_column(String(64), default="delete_after_approval", nullable=False)
    patient_consent_given: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    patient_consent_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    summary_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    approved_by_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    shared_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    warning_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    raw_diarization_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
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

    patient: Mapped["Patient"] = relationship("Patient", back_populates="consultations")
    created_by: Mapped["User"] = relationship(
        "User",
        back_populates="created_consultations",
        foreign_keys=[created_by_user_id],
    )
    participants: Mapped[List["ConsultationParticipant"]] = relationship(
        "ConsultationParticipant",
        back_populates="consultation",
        cascade="all, delete-orphan",
        order_by="ConsultationParticipant.id",
    )
    segments: Mapped[List["ConsultationSpeakerSegment"]] = relationship(
        "ConsultationSpeakerSegment",
        back_populates="consultation",
        cascade="all, delete-orphan",
        order_by="ConsultationSpeakerSegment.sequence_number",
    )
    match_reviews: Mapped[List["SpeakerMatchReview"]] = relationship(
        "SpeakerMatchReview",
        back_populates="consultation",
        cascade="all, delete-orphan",
        order_by="SpeakerMatchReview.id",
    )
    versions: Mapped[List["TranscriptVersion"]] = relationship(
        "TranscriptVersion",
        back_populates="consultation",
        cascade="all, delete-orphan",
        order_by="TranscriptVersion.version_number",
    )
    audit_logs: Mapped[List["ConsultationAuditLog"]] = relationship(
        "ConsultationAuditLog",
        back_populates="consultation",
        cascade="all, delete-orphan",
        order_by="ConsultationAuditLog.created_at.desc()",
    )


class ConsultationParticipant(Base):
    """Doctor, patient, or unknown speaker participant in a consultation."""

    __tablename__ = "consultation_participants"
    __table_args__ = (
        UniqueConstraint("consultation_id", "speaker_tag", name="uq_consult_participant_tag"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    consultation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("consultations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    doctor_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    patient_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("patients.id", ondelete="SET NULL"),
        nullable=True,
    )
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    speaker_tag: Mapped[str] = mapped_column(String(64), nullable=False)
    color_hex: Mapped[str] = mapped_column(String(16), default="#38bdf8", nullable=False)
    joined_at_offset_seconds: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    added_by_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    voice_match_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    consultation: Mapped["Consultation"] = relationship("Consultation", back_populates="participants")
    segments: Mapped[List["ConsultationSpeakerSegment"]] = relationship(
        "ConsultationSpeakerSegment",
        back_populates="participant",
    )


class ConsultationSpeakerSegment(Base):
    """Chronological diarized and speaker-reconciled turn in a medical consultation."""

    __tablename__ = "consultation_speaker_segments"
    __table_args__ = (
        UniqueConstraint("consultation_id", "sequence_number", name="uq_consult_seg_seq"),
        Index("ix_consult_segments_consult_seq", "consultation_id", "sequence_number"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    consultation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("consultations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    participant_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("consultation_participants.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    sequence_number: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_gemini_speaker_label: Mapped[str] = mapped_column(String(64), nullable=False)
    speaker_role: Mapped[str] = mapped_column(String(32), default="unknown", nullable=False)
    speaker_display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    start_time: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    end_time: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    detected_language: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)
    detected_language_name: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    original_text: Mapped[str] = mapped_column(Text, nullable=False)
    romanized_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    translated_text: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    voice_match_status: Mapped[str] = mapped_column(String(32), default="unmatched", nullable=False)
    matched_doctor_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    match_confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    is_edited: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    consultation: Mapped["Consultation"] = relationship("Consultation", back_populates="segments")
    participant: Mapped[Optional["ConsultationParticipant"]] = relationship(
        "ConsultationParticipant",
        back_populates="segments",
    )


class SpeakerMatchReview(Base):
    """Voice identification evidence, confidence score, and manual override history."""

    __tablename__ = "speaker_match_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    consultation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("consultations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    segment_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("consultation_speaker_segments.id", ondelete="CASCADE"),
        nullable=True,
    )
    chunk_index: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    chunk_start_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    chunk_end_seconds: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    candidate_doctor_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    similarity_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    model_version: Mapped[str] = mapped_column(String(64), default="speechbrain/spkrec-ecapa-voxceleb", nullable=False)
    notes: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    consultation: Mapped["Consultation"] = relationship("Consultation", back_populates="match_reviews")


class TranscriptVersion(Base):
    """Immutable original AI transcript + doctor draft and approved snapshot versions."""

    __tablename__ = "transcript_versions"
    __table_args__ = (
        UniqueConstraint("consultation_id", "version_number", name="uq_consult_version_num"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    consultation_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("consultations.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    version_type: Mapped[str] = mapped_column(String(32), nullable=False)
    edited_by_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    segments_snapshot_json: Mapped[Any] = mapped_column(JSON, nullable=False)
    summary_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    change_note: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    consultation: Mapped["Consultation"] = relationship("Consultation", back_populates="versions")


class ConsultationAuditLog(Base):
    """Privacy and clinical review audit log for consultation events and audio disposal."""

    __tablename__ = "consultation_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    consultation_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("consultations.id", ondelete="CASCADE"),
        index=True,
        nullable=True,
    )
    actor_user_id: Mapped[Optional[int]] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        index=True,
        nullable=True,
    )
    action: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    details_json: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        index=True,
        nullable=False,
    )

    consultation: Mapped[Optional["Consultation"]] = relationship("Consultation", back_populates="audit_logs")
