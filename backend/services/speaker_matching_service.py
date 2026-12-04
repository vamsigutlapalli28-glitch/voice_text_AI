"""Calibrated multi-doctor cosine similarity matching and clinical speaker attribution service."""

from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence

from sqlalchemy.orm import Session, joinedload

from config import Settings
from database.models import DoctorVoiceProfile, User
from services.voice_embedding_service import (
    AudioQualityMetrics,
    DecodedPcmAudio,
    VoiceEmbeddingExtractor,
    VoiceModelUnavailableError,
    analyze_audio_quality,
    cosine_similarity,
    decrypt_embedding,
)


@dataclass(frozen=True)
class EnrolledDoctorVoice:
    """Decrypted active enrolled doctor voice reference kept transiently in memory."""

    doctor_user_id: int
    display_name: str
    specialty: Optional[str]
    embedding: List[float]
    model_version: str


@dataclass(frozen=True)
class DoctorScoreCandidate:
    """Cosine similarity score against one candidate doctor."""

    doctor_user_id: int
    display_name: str
    similarity_score: float


@dataclass(frozen=True)
class ChunkSpeakerMatchResult:
    """Calibrated identification outcome for an audio chunk or speech segment."""

    decision: str
    speaker_role: str
    display_name: str
    matched_doctor_user_id: Optional[int]
    confidence: Optional[float]
    voice_match_status: str
    candidates: List[DoctorScoreCandidate]
    reason: str
    quality: Optional[AudioQualityMetrics] = None


def load_active_enrolled_doctors(
    db: Session,
    settings: Settings,
    *,
    doctor_user_ids: Optional[Sequence[int]] = None,
) -> List[EnrolledDoctorVoice]:
    """Load decrypted embeddings for active consented doctor profiles."""
    query = (
        db.query(DoctorVoiceProfile)
        .options(joinedload(DoctorVoiceProfile.user))
        .filter(
            DoctorVoiceProfile.status == "active",
            DoctorVoiceProfile.consent_given.is_(True),
            DoctorVoiceProfile.revoked_at.is_(None),
        )
    )
    if doctor_user_ids is not None:
        clean_ids = [int(uid) for uid in doctor_user_ids if uid is not None]
        if not clean_ids:
            return []
        query = query.filter(DoctorVoiceProfile.user_id.in_(clean_ids))

    profiles = query.all()
    enrolled: List[EnrolledDoctorVoice] = []
    for profile in profiles:
        user: Optional[User] = profile.user
        if not user or (user.role or "doctor").lower() not in {"doctor", "admin"}:
            continue
        vector = decrypt_embedding(profile.encrypted_embedding, settings)
        display_name = user.name if user.name.lower().startswith("dr.") else f"Dr. {user.name}"
        enrolled.append(
            EnrolledDoctorVoice(
                doctor_user_id=user.id,
                display_name=display_name,
                specialty=user.specialty,
                embedding=vector,
                model_version=profile.model_version,
            )
        )
    return enrolled


def match_pcm_against_doctors(
    *,
    decoded: DecodedPcmAudio,
    enrolled_doctors: Sequence[EnrolledDoctorVoice],
    extractor: VoiceEmbeddingExtractor,
    settings: Settings,
) -> ChunkSpeakerMatchResult:
    """Evaluate a decoded audio segment against enrolled doctors with strict calibration."""
    try:
        quality = analyze_audio_quality(decoded)
    except ValueError as exc:
        return ChunkSpeakerMatchResult(
            decision="short_chunk_rejected",
            speaker_role="unknown",
            display_name="Unknown Speaker",
            matched_doctor_user_id=None,
            confidence=None,
            voice_match_status="unmatched",
            candidates=[],
            reason=str(exc),
        )

    if quality.duration_seconds < settings.voice_min_chunk_seconds:
        return ChunkSpeakerMatchResult(
            decision="short_chunk_rejected",
            speaker_role="unknown",
            display_name="Uncertain (Short Segment)",
            matched_doctor_user_id=None,
            confidence=None,
            voice_match_status="uncertain",
            candidates=[],
            reason=f"Segment duration {quality.duration_seconds:.2f}s is below {settings.voice_min_chunk_seconds:.1f}s minimum.",
            quality=quality,
        )

    if quality.rms_level < 0.004 or quality.active_speech_seconds < 0.45:
        return ChunkSpeakerMatchResult(
            decision="unknown",
            speaker_role="unknown",
            display_name="Unknown Speaker",
            matched_doctor_user_id=None,
            confidence=None,
            voice_match_status="unmatched",
            candidates=[],
            reason="Segment contains insufficient speech energy for reliable voice matching.",
            quality=quality,
        )

    if not enrolled_doctors:
        return ChunkSpeakerMatchResult(
            decision="unknown",
            speaker_role="unknown",
            display_name="Unknown Speaker",
            matched_doctor_user_id=None,
            confidence=None,
            voice_match_status="unmatched",
            candidates=[],
            reason="No enrolled doctors are active for voice matching in this consultation.",
            quality=quality,
        )

    if quality.is_overlapping_suspected:
        return ChunkSpeakerMatchResult(
            decision="overlapping_rejected",
            speaker_role="unknown",
            display_name="Uncertain / Overlapping Speech",
            matched_doctor_user_id=None,
            confidence=None,
            voice_match_status="uncertain",
            candidates=[],
            reason="Noisy or overlapping acoustic signature detected; flagged for doctor confirmation.",
            quality=quality,
        )

    try:
        extracted = extractor.extract_embedding(decoded.samples, decoded.sample_rate)
    except VoiceModelUnavailableError as exc:
        return ChunkSpeakerMatchResult(
            decision="model_unavailable",
            speaker_role="unknown",
            display_name="Voice ID Unavailable",
            matched_doctor_user_id=None,
            confidence=None,
            voice_match_status="unavailable",
            candidates=[],
            reason=str(exc),
            quality=quality,
        )

    scores: List[DoctorScoreCandidate] = []
    for doc in enrolled_doctors:
        sim = cosine_similarity(extracted.vector, doc.embedding)
        scores.append(
            DoctorScoreCandidate(
                doctor_user_id=doc.doctor_user_id,
                display_name=doc.display_name,
                similarity_score=round(sim, 4),
            )
        )
    scores.sort(key=lambda c: c.similarity_score, reverse=True)

    top = scores[0]
    runner_up_score = scores[1].similarity_score if len(scores) > 1 else -1.0
    margin = top.similarity_score - runner_up_score

    if (
        top.similarity_score >= settings.voice_match_threshold
        and (len(scores) == 1 or margin >= settings.voice_match_margin_threshold)
    ):
        return ChunkSpeakerMatchResult(
            decision="matched",
            speaker_role="doctor",
            display_name=top.display_name,
            matched_doctor_user_id=top.doctor_user_id,
            confidence=top.similarity_score,
            voice_match_status="matched",
            candidates=scores,
            reason=(
                f"Matched {top.display_name} with cosine similarity {top.similarity_score:.3f} "
                f"(threshold {settings.voice_match_threshold:.2f})."
            ),
            quality=quality,
        )

    if top.similarity_score >= settings.voice_uncertain_threshold:
        return ChunkSpeakerMatchResult(
            decision="uncertain",
            speaker_role="unknown",
            display_name=f"Uncertain ({top.display_name}?)",
            matched_doctor_user_id=None,
            confidence=top.similarity_score,
            voice_match_status="uncertain",
            candidates=scores,
            reason=(
                f"Ambiguous similarity to {top.display_name} ({top.similarity_score:.3f}); "
                "below confident threshold or too close to another enrolled doctor."
            ),
            quality=quality,
        )

    return ChunkSpeakerMatchResult(
        decision="unknown",
        speaker_role="patient",
        display_name="Non-Doctor Speaker",
        matched_doctor_user_id=None,
        confidence=top.similarity_score,
        voice_match_status="unmatched",
        candidates=scores,
        reason=(
            f"Voice did not match any enrolled doctor (top similarity {top.similarity_score:.3f} "
            f"< {settings.voice_uncertain_threshold:.2f})."
        ),
        quality=quality,
    )
