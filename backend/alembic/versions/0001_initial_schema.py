"""Initial PostgreSQL schema for users, transcriptions, metadata, and usage statistics.

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-02 13:08:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_initial_schema"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("preferred_language", sa.String(length=16), server_default="auto", nullable=False),
        sa.Column("theme_preference", sa.String(length=32), server_default="dark-navy", nullable=False),
        sa.Column("default_model", sa.String(length=64), server_default="gpt-transcribe", nullable=False),
        sa.Column("token_version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_users_email"), "users", ["email"], unique=True)
    op.create_index(op.f("ix_users_id"), "users", ["id"], unique=False)

    op.create_table(
        "transcriptions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("transcript_text", sa.Text(), nullable=False),
        sa.Column("detected_language", sa.String(length=16), nullable=True),
        sa.Column("selected_model", sa.String(length=64), nullable=False),
        sa.Column("audio_duration", sa.Float(), nullable=True),
        sa.Column("processing_status", sa.String(length=32), server_default="completed", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("audio_duration IS NULL OR audio_duration >= 0", name="ck_audio_duration_nonneg"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_transcriptions_created_at"), "transcriptions", ["created_at"], unique=False)
    op.create_index(op.f("ix_transcriptions_detected_language"), "transcriptions", ["detected_language"], unique=False)
    op.create_index(op.f("ix_transcriptions_id"), "transcriptions", ["id"], unique=False)
    op.create_index("ix_transcriptions_user_created", "transcriptions", ["user_id", "created_at"], unique=False)
    op.create_index(op.f("ix_transcriptions_user_id"), "transcriptions", ["user_id"], unique=False)
    op.create_index("ix_transcriptions_user_language", "transcriptions", ["user_id", "detected_language"], unique=False)

    op.create_table(
        "transcription_metadata",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("transcription_id", sa.Integer(), nullable=False),
        sa.Column("language_source", sa.String(length=32), server_default="auto-detected", nullable=False),
        sa.Column("detected_language_name", sa.String(length=64), nullable=True),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("transcription_mode", sa.String(length=40), server_default="online_batch", nullable=False),
        sa.Column("file_size_bytes", sa.Integer(), nullable=True),
        sa.Column("segments_json", sa.JSON(), nullable=True),
        sa.Column("summary_text", sa.Text(), nullable=True),
        sa.Column("keywords_json", sa.JSON(), nullable=True),
        sa.Column("translated_text", sa.Text(), nullable=True),
        sa.Column("translated_language", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["transcription_id"], ["transcriptions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_transcription_metadata_id"), "transcription_metadata", ["id"], unique=False)
    op.create_index(op.f("ix_transcription_metadata_transcription_id"), "transcription_metadata", ["transcription_id"], unique=True)

    op.create_table(
        "usage_statistics",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("total_transcriptions", sa.Integer(), server_default="0", nullable=False),
        sa.Column("total_audio_seconds", sa.Float(), server_default="0", nullable=False),
        sa.Column("total_words", sa.Integer(), server_default="0", nullable=False),
        sa.Column("last_transcription_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("total_audio_seconds >= 0", name="ck_usage_total_audio_nonneg"),
        sa.CheckConstraint("total_transcriptions >= 0", name="ck_usage_total_transcriptions_nonneg"),
        sa.CheckConstraint("total_words >= 0", name="ck_usage_total_words_nonneg"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_usage_statistics_id"), "usage_statistics", ["id"], unique=False)
    op.create_index(op.f("ix_usage_statistics_user_id"), "usage_statistics", ["user_id"], unique=True)


def downgrade() -> None:
    op.drop_index(op.f("ix_usage_statistics_user_id"), table_name="usage_statistics")
    op.drop_index(op.f("ix_usage_statistics_id"), table_name="usage_statistics")
    op.drop_table("usage_statistics")

    op.drop_index(op.f("ix_transcription_metadata_transcription_id"), table_name="transcription_metadata")
    op.drop_index(op.f("ix_transcription_metadata_id"), table_name="transcription_metadata")
    op.drop_table("transcription_metadata")

    op.drop_index("ix_transcriptions_user_language", table_name="transcriptions")
    op.drop_index(op.f("ix_transcriptions_user_id"), table_name="transcriptions")
    op.drop_index("ix_transcriptions_user_created", table_name="transcriptions")
    op.drop_index(op.f("ix_transcriptions_id"), table_name="transcriptions")
    op.drop_index(op.f("ix_transcriptions_detected_language"), table_name="transcriptions")
    op.drop_index(op.f("ix_transcriptions_created_at"), table_name="transcriptions")
    op.drop_table("transcriptions")

    op.drop_index(op.f("ix_users_id"), table_name="users")
    op.drop_index(op.f("ix_users_email"), table_name="users")
    op.drop_table("users")
