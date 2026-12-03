"""Add multilingual conversations, speakers, segments, and segment translations tables.

Revision ID: 0003_multilingual_conv
Revises: 0002_add_romanized_text
Create Date: 2026-12-03 15:35:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_multilingual_conv"
down_revision: Union[str, None] = "0002_add_romanized_text"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "conversations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("source_filename", sa.String(length=255), nullable=False),
        sa.Column("audio_path", sa.String(length=500), nullable=True),
        sa.Column("audio_mime_type", sa.String(length=64), nullable=True),
        sa.Column("target_language", sa.String(length=16), server_default="en", nullable=False),
        sa.Column("language_mode", sa.String(length=16), server_default="auto", nullable=False),
        sa.Column("auto_translate", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="queued", nullable=False),
        sa.Column("current_stage", sa.String(length=64), server_default="uploading", nullable=False),
        sa.Column("speaker_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("experimental_speaker_warning", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        sa.Column("selected_model", sa.String(length=64), server_default="gemini-3.5-transcribe", nullable=False),
        sa.Column("idempotency_key", sa.String(length=64), nullable=True),
        sa.Column("warning_message", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("duration_seconds IS NULL OR duration_seconds >= 0", name="ck_conv_duration_nonneg"),
        sa.CheckConstraint("speaker_count >= 0", name="ck_conv_speaker_count_nonneg"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_conversations_created_at"), "conversations", ["created_at"], unique=False)
    op.create_index(op.f("ix_conversations_id"), "conversations", ["id"], unique=False)
    op.create_index(op.f("ix_conversations_status"), "conversations", ["status"], unique=False)
    op.create_index("ix_conversations_user_created", "conversations", ["user_id", "created_at"], unique=False)
    op.create_index(op.f("ix_conversations_user_id"), "conversations", ["user_id"], unique=False)
    op.create_index("ix_conversations_user_idempotency", "conversations", ["user_id", "idempotency_key"], unique=False)

    op.create_table(
        "conversation_speakers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=False),
        sa.Column("speaker_label", sa.String(length=64), nullable=False),
        sa.Column("display_name", sa.String(length=100), nullable=False),
        sa.Column("color_hex", sa.String(length=16), server_default="#7c3aed", nullable=False),
        sa.Column("preferred_language", sa.String(length=16), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("conversation_id", "speaker_label", name="uq_conv_speaker_label"),
    )
    op.create_index(op.f("ix_conversation_speakers_conversation_id"), "conversation_speakers", ["conversation_id"], unique=False)
    op.create_index(op.f("ix_conversation_speakers_id"), "conversation_speakers", ["id"], unique=False)

    op.create_table(
        "conversation_segments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=False),
        sa.Column("speaker_id", sa.Integer(), nullable=False),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("start_time", sa.Float(), nullable=True),
        sa.Column("end_time", sa.Float(), nullable=True),
        sa.Column("detected_language", sa.String(length=16), nullable=True),
        sa.Column("detected_language_name", sa.String(length=64), nullable=True),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["speaker_id"], ["conversation_speakers.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("conversation_id", "sequence_number", name="uq_conv_segment_seq"),
    )
    op.create_index("ix_conv_segments_conv_seq", "conversation_segments", ["conversation_id", "sequence_number"], unique=False)
    op.create_index(op.f("ix_conversation_segments_conversation_id"), "conversation_segments", ["conversation_id"], unique=False)
    op.create_index(op.f("ix_conversation_segments_id"), "conversation_segments", ["id"], unique=False)
    op.create_index(op.f("ix_conversation_segments_speaker_id"), "conversation_segments", ["speaker_id"], unique=False)

    op.create_table(
        "segment_translations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("segment_id", sa.Integer(), nullable=False),
        sa.Column("target_language", sa.String(length=16), nullable=False),
        sa.Column("target_language_name", sa.String(length=64), nullable=True),
        sa.Column("translated_text", sa.Text(), nullable=False),
        sa.Column("translation_status", sa.String(length=32), server_default="completed", nullable=False),
        sa.Column("model_used", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["segment_id"], ["conversation_segments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("segment_id", "target_language", name="uq_segment_target_lang"),
    )
    op.create_index(op.f("ix_segment_translations_id"), "segment_translations", ["id"], unique=False)
    op.create_index(op.f("ix_segment_translations_segment_id"), "segment_translations", ["segment_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_segment_translations_segment_id"), table_name="segment_translations")
    op.drop_index(op.f("ix_segment_translations_id"), table_name="segment_translations")
    op.drop_table("segment_translations")

    op.drop_index(op.f("ix_conversation_segments_speaker_id"), table_name="conversation_segments")
    op.drop_index(op.f("ix_conversation_segments_id"), table_name="conversation_segments")
    op.drop_index(op.f("ix_conversation_segments_conversation_id"), table_name="conversation_segments")
    op.drop_index("ix_conv_segments_conv_seq", table_name="conversation_segments")
    op.drop_table("conversation_segments")

    op.drop_index(op.f("ix_conversation_speakers_id"), table_name="conversation_speakers")
    op.drop_index(op.f("ix_conversation_speakers_conversation_id"), table_name="conversation_speakers")
    op.drop_table("conversation_speakers")

    op.drop_index("ix_conversations_user_idempotency", table_name="conversations")
    op.drop_index(op.f("ix_conversations_user_id"), table_name="conversations")
    op.drop_index("ix_conversations_user_created", "conversations")
    op.drop_index(op.f("ix_conversations_status"), table_name="conversations")
    op.drop_index(op.f("ix_conversations_id"), table_name="conversations")
    op.drop_index(op.f("ix_conversations_created_at"), table_name="conversations")
    op.drop_table("conversations")
