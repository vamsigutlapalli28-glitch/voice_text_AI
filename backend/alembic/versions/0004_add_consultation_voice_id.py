"""Add Doctor-Patient Consultation, Voice Profile, Review, Versioning, and Audit tables.

Revision ID: 0004_consult_voice_id
Revises: 0003_multilingual_conv
Create Date: 2026-12-04 15:20:00
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_consult_voice_id"
down_revision: Union[str, None] = "0003_multilingual_conv"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.add_column(sa.Column("role", sa.String(length=24), server_default="doctor", nullable=False))
        batch_op.add_column(sa.Column("specialty", sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column("phone", sa.String(length=32), nullable=True))
    op.create_index(op.f("ix_users_role"), "users", ["role"], unique=False)
    op.create_index(op.f("ix_users_phone"), "users", ["phone"], unique=False)

    op.create_table(
        "patients",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("linked_user_id", sa.Integer(), nullable=True),
        sa.Column("full_name", sa.String(length=120), nullable=False),
        sa.Column("patient_code", sa.String(length=32), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=True),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("date_of_birth", sa.String(length=32), nullable=True),
        sa.Column("gender", sa.String(length=32), nullable=True),
        sa.Column("preferred_language", sa.String(length=16), server_default="auto", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["linked_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_patients_id"), "patients", ["id"], unique=False)
    op.create_index(op.f("ix_patients_created_by_user_id"), "patients", ["created_by_user_id"], unique=False)
    op.create_index(op.f("ix_patients_linked_user_id"), "patients", ["linked_user_id"], unique=False)
    op.create_index(op.f("ix_patients_full_name"), "patients", ["full_name"], unique=False)
    op.create_index(op.f("ix_patients_patient_code"), "patients", ["patient_code"], unique=True)
    op.create_index(op.f("ix_patients_phone"), "patients", ["phone"], unique=False)
    op.create_index(op.f("ix_patients_email"), "patients", ["email"], unique=False)
    op.create_index("ix_patients_name_phone", "patients", ["full_name", "phone"], unique=False)

    op.create_table(
        "doctor_voice_profiles",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("encrypted_embedding", sa.Text(), nullable=False),
        sa.Column("embedding_dim", sa.Integer(), server_default="192", nullable=False),
        sa.Column("model_name", sa.String(length=128), server_default="speechbrain/spkrec-ecapa-tdnn", nullable=False),
        sa.Column("model_version", sa.String(length=64), server_default="ecapa-tdnn-v1", nullable=False),
        sa.Column("sample_rate", sa.Integer(), server_default="16000", nullable=False),
        sa.Column("duration_seconds", sa.Float(), nullable=False),
        sa.Column("snr_db", sa.Float(), nullable=True),
        sa.Column("rms_level", sa.Float(), nullable=True),
        sa.Column("quality_score", sa.Float(), server_default="1.0", nullable=False),
        sa.Column("consent_given", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("consent_version", sa.String(length=32), server_default="v1.0", nullable=False),
        sa.Column("consent_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("status", sa.String(length=32), server_default="active", nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("user_id"),
    )
    op.create_index(op.f("ix_doctor_voice_profiles_id"), "doctor_voice_profiles", ["id"], unique=False)
    op.create_index(op.f("ix_doctor_voice_profiles_status"), "doctor_voice_profiles", ["status"], unique=False)
    op.create_index(op.f("ix_doctor_voice_profiles_user_id"), "doctor_voice_profiles", ["user_id"], unique=True)

    op.create_table(
        "consultations",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("consultation_code", sa.String(length=32), nullable=False),
        sa.Column("patient_id", sa.Integer(), nullable=False),
        sa.Column("created_by_user_id", sa.Integer(), nullable=False),
        sa.Column("conversation_id", sa.Integer(), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("chief_complaint", sa.String(length=500), nullable=True),
        sa.Column("target_language", sa.String(length=16), server_default="en", nullable=False),
        sa.Column("language_mode", sa.String(length=16), server_default="auto", nullable=False),
        sa.Column("selected_model", sa.String(length=64), server_default="gemini-3.5-transcribe", nullable=False),
        sa.Column("status", sa.String(length=32), server_default="recording", nullable=False),
        sa.Column("current_stage", sa.String(length=64), server_default="recording", nullable=False),
        sa.Column("recording_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recording_ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_seconds", sa.Float(), nullable=True),
        sa.Column("audio_path", sa.String(length=500), nullable=True),
        sa.Column("audio_deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("audio_retention_policy", sa.String(length=64), server_default="delete_after_approval", nullable=False),
        sa.Column("patient_consent_given", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("patient_consent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("summary_notes", sa.Text(), nullable=True),
        sa.Column("approved_by_user_id", sa.Integer(), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("shared_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("warning_message", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("raw_diarization_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("duration_seconds IS NULL OR duration_seconds >= 0", name="ck_consult_duration_nonneg"),
        sa.ForeignKeyConstraint(["approved_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_consultations_id"), "consultations", ["id"], unique=False)
    op.create_index(op.f("ix_consultations_consultation_code"), "consultations", ["consultation_code"], unique=True)
    op.create_index(op.f("ix_consultations_patient_id"), "consultations", ["patient_id"], unique=False)
    op.create_index(op.f("ix_consultations_created_by_user_id"), "consultations", ["created_by_user_id"], unique=False)
    op.create_index(op.f("ix_consultations_status"), "consultations", ["status"], unique=False)
    op.create_index(op.f("ix_consultations_created_at"), "consultations", ["created_at"], unique=False)
    op.create_index("ix_consultations_creator_created", "consultations", ["created_by_user_id", "created_at"], unique=False)
    op.create_index("ix_consultations_patient_status", "consultations", ["patient_id", "status"], unique=False)

    op.create_table(
        "consultation_participants",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("consultation_id", sa.Integer(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("doctor_user_id", sa.Integer(), nullable=True),
        sa.Column("patient_id", sa.Integer(), nullable=True),
        sa.Column("display_name", sa.String(length=120), nullable=False),
        sa.Column("speaker_tag", sa.String(length=64), nullable=False),
        sa.Column("color_hex", sa.String(length=16), server_default="#38bdf8", nullable=False),
        sa.Column("joined_at_offset_seconds", sa.Float(), server_default="0.0", nullable=False),
        sa.Column("added_by_user_id", sa.Integer(), nullable=True),
        sa.Column("voice_match_enabled", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["added_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["consultation_id"], ["consultations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["doctor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["patient_id"], ["patients.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("consultation_id", "speaker_tag", name="uq_consult_participant_tag"),
    )
    op.create_index(op.f("ix_consultation_participants_id"), "consultation_participants", ["id"], unique=False)
    op.create_index(op.f("ix_consultation_participants_consultation_id"), "consultation_participants", ["consultation_id"], unique=False)
    op.create_index(op.f("ix_consultation_participants_doctor_user_id"), "consultation_participants", ["doctor_user_id"], unique=False)

    op.create_table(
        "consultation_speaker_segments",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("consultation_id", sa.Integer(), nullable=False),
        sa.Column("participant_id", sa.Integer(), nullable=True),
        sa.Column("sequence_number", sa.Integer(), nullable=False),
        sa.Column("raw_gemini_speaker_label", sa.String(length=64), nullable=False),
        sa.Column("speaker_role", sa.String(length=32), server_default="unknown", nullable=False),
        sa.Column("speaker_display_name", sa.String(length=120), nullable=False),
        sa.Column("start_time", sa.Float(), nullable=True),
        sa.Column("end_time", sa.Float(), nullable=True),
        sa.Column("detected_language", sa.String(length=16), nullable=True),
        sa.Column("detected_language_name", sa.String(length=64), nullable=True),
        sa.Column("original_text", sa.Text(), nullable=False),
        sa.Column("romanized_text", sa.Text(), nullable=True),
        sa.Column("translated_text", sa.Text(), nullable=True),
        sa.Column("voice_match_status", sa.String(length=32), server_default="unmatched", nullable=False),
        sa.Column("matched_doctor_user_id", sa.Integer(), nullable=True),
        sa.Column("match_confidence", sa.Float(), nullable=True),
        sa.Column("is_edited", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["consultation_id"], ["consultations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["matched_doctor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["participant_id"], ["consultation_participants.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("consultation_id", "sequence_number", name="uq_consult_seg_seq"),
    )
    op.create_index(op.f("ix_consultation_speaker_segments_id"), "consultation_speaker_segments", ["id"], unique=False)
    op.create_index(op.f("ix_consultation_speaker_segments_consultation_id"), "consultation_speaker_segments", ["consultation_id"], unique=False)
    op.create_index(op.f("ix_consultation_speaker_segments_participant_id"), "consultation_speaker_segments", ["participant_id"], unique=False)
    op.create_index("ix_consult_segments_consult_seq", "consultation_speaker_segments", ["consultation_id", "sequence_number"], unique=False)

    op.create_table(
        "speaker_match_reviews",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("consultation_id", sa.Integer(), nullable=False),
        sa.Column("segment_id", sa.Integer(), nullable=True),
        sa.Column("chunk_index", sa.Integer(), nullable=True),
        sa.Column("chunk_start_seconds", sa.Float(), nullable=True),
        sa.Column("chunk_end_seconds", sa.Float(), nullable=True),
        sa.Column("candidate_doctor_user_id", sa.Integer(), nullable=True),
        sa.Column("similarity_score", sa.Float(), nullable=True),
        sa.Column("decision", sa.String(length=32), nullable=False),
        sa.Column("model_version", sa.String(length=64), server_default="speechbrain/spkrec-ecapa-tdnn", nullable=False),
        sa.Column("notes", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["candidate_doctor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["consultation_id"], ["consultations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["segment_id"], ["consultation_speaker_segments.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_speaker_match_reviews_id"), "speaker_match_reviews", ["id"], unique=False)
    op.create_index(op.f("ix_speaker_match_reviews_consultation_id"), "speaker_match_reviews", ["consultation_id"], unique=False)

    op.create_table(
        "transcript_versions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("consultation_id", sa.Integer(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("version_type", sa.String(length=32), nullable=False),
        sa.Column("edited_by_user_id", sa.Integer(), nullable=True),
        sa.Column("segments_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("summary_notes", sa.Text(), nullable=True),
        sa.Column("change_note", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["consultation_id"], ["consultations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["edited_by_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("consultation_id", "version_number", name="uq_consult_version_num"),
    )
    op.create_index(op.f("ix_transcript_versions_id"), "transcript_versions", ["id"], unique=False)
    op.create_index(op.f("ix_transcript_versions_consultation_id"), "transcript_versions", ["consultation_id"], unique=False)

    op.create_table(
        "consultation_audit_logs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("consultation_id", sa.Integer(), nullable=True),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("action", sa.String(length=64), nullable=False),
        sa.Column("details_json", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["users.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["consultation_id"], ["consultations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_consultation_audit_logs_id"), "consultation_audit_logs", ["id"], unique=False)
    op.create_index(op.f("ix_consultation_audit_logs_consultation_id"), "consultation_audit_logs", ["consultation_id"], unique=False)
    op.create_index(op.f("ix_consultation_audit_logs_actor_user_id"), "consultation_audit_logs", ["actor_user_id"], unique=False)
    op.create_index(op.f("ix_consultation_audit_logs_action"), "consultation_audit_logs", ["action"], unique=False)
    op.create_index(op.f("ix_consultation_audit_logs_created_at"), "consultation_audit_logs", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_table("consultation_audit_logs")
    op.drop_table("transcript_versions")
    op.drop_table("speaker_match_reviews")
    op.drop_table("consultation_speaker_segments")
    op.drop_table("consultation_participants")
    op.drop_table("consultations")
    op.drop_table("doctor_voice_profiles")
    op.drop_table("patients")
    op.drop_index(op.f("ix_users_phone"), table_name="users")
    op.drop_index(op.f("ix_users_role"), table_name="users")
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("phone")
        batch_op.drop_column("specialty")
        batch_op.drop_column("role")
