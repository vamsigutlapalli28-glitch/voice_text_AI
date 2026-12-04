"""Comprehensive end-to-end backend tests for VoiceTextAI Consultations, Doctor Voice ID, Privacy Cleanup & Patient Portal."""

import io
import json
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Optional
import wave

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import httpx
from sqlalchemy import create_engine, event, inspect
from sqlalchemy.orm import sessionmaker

from api.transcription import get_client_factory
from api.voice_profiles import get_voice_extractor_factory
from config import Settings, get_settings
from database.db import Base, get_db
from database.models import Consultation, ConsultationAuditLog, DoctorVoiceProfile
from main import app
from services.voice_embedding_service import (
    ExtractedVoiceEmbedding,
    VoiceModelUnavailableError,
    decrypt_embedding,
)


def _make_speech_like_wav(
    duration_seconds: float = 11.0,
    sample_rate: int = 16000,
    freq_hz: float = 220.0,
    amplitude: float = 0.25,
    silence_after: Optional[float] = None,
) -> bytes:
    """Generate deterministic non-silent voiced PCM WAV audio (sinusoid with amplitude envelope)."""
    total_frames = int(duration_seconds * sample_rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(total_frames):
            t = i / float(sample_rate)
            # Envelope gives speech-like dynamic contrast so SNR > 5 dB
            if silence_after is not None and t >= silence_after:
                val = 0.0
            else:
                env = 0.25 if (int(t * 4) % 5 == 4) else 1.0
                val = amplitude * env * math.sin(2.0 * math.pi * freq_hz * t)
            sample_i16 = max(-32767, min(32767, int(val * 32767)))
            frames.extend(int(sample_i16).to_bytes(2, "little", signed=True))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _make_multi_speaker_wav(sample_rate: int = 16000) -> bytes:
    """Create 9.0s WAV: [0-3s]=220Hz (Dr. Priya), [3-6s]=550Hz (Patient), [6-9s]=360Hz (Dr. Arjun)."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(int(9.0 * sample_rate)):
            t = i / float(sample_rate)
            if t < 3.0:
                freq = 220.0
            elif t < 6.0:
                freq = 550.0
            else:
                freq = 360.0
            env = 0.35 if (int(t * 5) % 4 == 3) else 1.0
            val = 0.25 * env * math.sin(2.0 * math.pi * freq * t)
            sample_i16 = max(-32767, min(32767, int(val * 32767)))
            frames.extend(int(sample_i16).to_bytes(2, "little", signed=True))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


class DeterministicFrequencyExtractor:
    """
    Deterministic frequency-signature extractor for automated test verification of real
    cosine math, calibrated thresholds, encryption, and multi-speaker reconciliation.
    """

    model_name = "speechbrain/spkrec-ecapa-tdnn"
    model_version = "ecapa-tdnn-test-v1"

    def extract_embedding(self, samples, sample_rate: int = 16000) -> ExtractedVoiceEmbedding:
        # Estimate dominant zero-crossing rate from time-domain PCM samples
        crossings = 0
        for a, b in zip(samples, samples[1:]):
            if (a >= 0 > b) or (a < 0 <= b):
                crossings += 1
        duration = max(0.01, len(samples) / float(sample_rate))
        est_freq = crossings / (2.0 * duration)

        # Build clean orthogonal basis embeddings per vocal signature
        if est_freq < 290:
            # Voice A (Dr. Priya ~220Hz)
            vec = [1.0, 0.0, 0.0] + [0.0] * 189
        elif est_freq < 450:
            # Voice B (Dr. Arjun ~360Hz)
            vec = [0.0, 1.0, 0.0] + [0.0] * 189
        else:
            # Voice C (Patient ~550Hz, distinct from both doctors!)
            vec = [0.0, 0.0, 1.0] + [0.0] * 189
        return ExtractedVoiceEmbedding(
            vector=vec,
            model_name=self.model_name,
            model_version=self.model_version,
            sample_rate=sample_rate,
        )


class UnavailableExtractor:
    """Simulates runtime where SpeechBrain / PyTorch weights are unavailable."""

    model_name = "speechbrain/spkrec-ecapa-tdnn"
    model_version = "ecapa-tdnn-unavailable"

    def extract_embedding(self, samples, sample_rate: int = 16000):
        raise VoiceModelUnavailableError("SpeechBrain/PyTorch not installed.")


def _create_isolated_db(tmp_path: Path):
    db_file = tmp_path / "consultations_test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    return engine, SessionLocal


def _setup_test_app(tmp_path: Path, SessionLocal, *, gemini_client=None, extractor=None):
    upload_dir = tmp_path / "uploads"
    private_dir = tmp_path / "private_audio"
    output_dir = tmp_path / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    private_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    test_settings = Settings(
        _env_file=None,
        secret_key="consultation-test-secret-key",
        voice_embedding_key="voiceprint-dedicated-encryption-secret",
        gemini_api_key="AIzaSyConsultTestKey000",
        gemini_api_version="v1beta",
        gemini_transcribe_model="gemini-3.5-transcribe",
        gemini_model="gemini-3.8-flash",
        gemini_max_retries=0,
        temp_upload_dir=str(upload_dir),
        private_audio_dir=str(private_dir),
        output_dir=str(output_dir),
    )

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    if gemini_client is not None:
        app.dependency_overrides[get_client_factory] = lambda: (lambda _s: gemini_client)
    if extractor is not None:
        app.dependency_overrides[get_voice_extractor_factory] = lambda: (lambda _s: extractor)
    return test_settings, private_dir


def _build_fake_gemini_client(*, fail_audio: bool = False):
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        # Diarized audio call vs text translation/transliteration calls
        has_inline_audio = any(
            isinstance(part, dict) and ("inlineData" in part or "inline_data" in part)
            for content in body.get("contents", [])
            for part in content.get("parts", [])
        )
        if has_inline_audio:
            if fail_audio:
                return httpx.Response(500, json={"error": {"message": "Gemini outage"}})
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "parts": [
                                    {
                                        "text": (
                                            "Speaker 1 [00:00 - 00:03]: Hello Rahul, tell me about your fever.\n"
                                            "Speaker 2 [00:03 - 00:06]: నాకు రెండు రోజులుగా జ్వరంగా ఉంది.\n"
                                            "Speaker 3 [00:06 - 00:09]: Please check blood pressure as well."
                                        )
                                    }
                                ]
                            }
                        }
                    ]
                },
            )
        prompt_text = json.dumps(body)
        if "romanized_text" in prompt_text or "transliterat" in prompt_text.lower():
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {"content": {"parts": [{"text": json.dumps({"romanized_text": "Naaku rendu rojuluga jwaramga undi."})}]}}
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {"content": {"parts": [{"text": "I have had a fever for two days."}]}}
                ]
            },
        )

    from google import genai
    from google.genai import types

    return genai.Client(
        api_key="AIzaSyConsultTestKey000",
        http_options=types.HttpOptions(
            api_version="v1beta",
            httpx_client=httpx.Client(transport=httpx.MockTransport(handler)),
        ),
    )


def _register_and_auth(client: TestClient, *, name: str, email: str, role: str = "doctor") -> dict:
    resp = client.post(
        "/api/auth/register",
        json={
            "name": name,
            "email": email,
            "password": "StrongPassword123!",
            "role": role,
            "specialty": "Internal Medicine" if role == "doctor" else None,
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()
    return {
        "headers": {"Authorization": f"Bearer {data['access_token']}"},
        "user": data["user"],
    }


def test_alembic_migration_upgrade_downgrade_non_destructive(tmp_path: Path) -> None:
    """Verify Alembic migrations 0001 -> 0004 upgrade cleanly, downgrade cleanly, and re-upgrade."""
    backend_dir = Path(__file__).resolve().parent.parent
    db_file = tmp_path / "alembic_consult.db"
    cfg = Config(str(backend_dir / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend_dir / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_file}")

    command.upgrade(cfg, "0003_multilingual_conv")
    engine = create_engine(f"sqlite:///{db_file}")
    assert "users" in inspect(engine).get_table_names()

    command.upgrade(cfg, "head")
    tables = set(inspect(engine).get_table_names())
    for required_table in {
        "users",
        "patients",
        "doctor_voice_profiles",
        "consultations",
        "consultation_participants",
        "consultation_speaker_segments",
        "speaker_match_reviews",
        "transcript_versions",
        "consultation_audit_logs",
    }:
        assert required_table in tables

    command.downgrade(cfg, "0003_multilingual_conv")
    tables_after_down = set(inspect(engine).get_table_names())
    assert "consultations" not in tables_after_down
    assert "users" in tables_after_down

    command.upgrade(cfg, "head")
    assert "consultations" in set(inspect(engine).get_table_names())


def test_voice_enrollment_validation_encryption_and_patient_role_rejection(tmp_path: Path) -> None:
    """Verify voice enrollment rejects short/silent/unconsented/patient uploads and stores only encrypted embeddings."""
    _engine, SessionLocal = _create_isolated_db(tmp_path)
    test_settings, _private = _setup_test_app(
        tmp_path,
        SessionLocal,
        gemini_client=_build_fake_gemini_client(),
        extractor=DeterministicFrequencyExtractor(),
    )

    try:
        with TestClient(app) as client:
            doctor = _register_and_auth(client, name="Dr. Priya", email="priya@clinic.org", role="doctor")
            patient = _register_and_auth(client, name="Rahul Patient", email="rahul@patient.org", role="patient")

            # Patient cannot enroll doctor biometric profile
            valid_wav = _make_speech_like_wav(duration_seconds=11.0, freq_hz=220.0)
            r_pat = client.post(
                "/api/voice-profile/enroll",
                headers=patient["headers"],
                data={"consent_given": "true"},
                files={"audio_file": ("voice.wav", valid_wav, "audio/wav")},
            )
            assert r_pat.status_code == 403

            # Reject missing consent
            r_noconsent = client.post(
                "/api/voice-profile/enroll",
                headers=doctor["headers"],
                data={"consent_given": "false"},
                files={"audio_file": ("voice.wav", valid_wav, "audio/wav")},
            )
            assert r_noconsent.status_code == 400

            # Reject too-short audio (<10s)
            short_wav = _make_speech_like_wav(duration_seconds=5.0, freq_hz=220.0)
            r_short = client.post(
                "/api/voice-profile/enroll",
                headers=doctor["headers"],
                data={"consent_given": "true"},
                files={"audio_file": ("short.wav", short_wav, "audio/wav")},
            )
            assert r_short.status_code == 422

            # Reject silent audio
            silent_wav = _make_speech_like_wav(duration_seconds=11.0, amplitude=0.0)
            r_silent = client.post(
                "/api/voice-profile/enroll",
                headers=doctor["headers"],
                data={"consent_given": "true"},
                files={"audio_file": ("silent.wav", silent_wav, "audio/wav")},
            )
            assert r_silent.status_code == 422

            # Successful enrollment encrypts embedding and never leaves raw audio file behind
            r_ok = client.post(
                "/api/voice-profile/enroll",
                headers=doctor["headers"],
                data={"consent_given": "true"},
                files={"audio_file": ("enroll.wav", valid_wav, "audio/wav")},
            )
            assert r_ok.status_code == 200, r_ok.text
            assert r_ok.json()["enrolled"] is True
            assert r_ok.json()["duration_seconds"] >= 10.0

            with SessionLocal() as db:
                prof = db.query(DoctorVoiceProfile).filter(DoctorVoiceProfile.user_id == doctor["user"]["id"]).first()
                assert prof is not None
                assert "1.0" not in prof.encrypted_embedding
                decrypted = decrypt_embedding(prof.encrypted_embedding, test_settings)
                assert decrypted[0] == 1.0

            # Unavailable SpeechBrain returns honest 503 instead of fake embedding
            app.dependency_overrides[get_voice_extractor_factory] = lambda: (lambda _s: UnavailableExtractor())
            r_unavail = client.post(
                "/api/voice-profile/enroll",
                headers=doctor["headers"],
                data={"consent_given": "true"},
                files={"audio_file": ("enroll.wav", valid_wav, "audio/wav")},
            )
            assert r_unavail.status_code == 503

            # Delete & revoke consent removes biometric profile cleanly
            r_del = client.delete("/api/voice-profile/me", headers=doctor["headers"])
            assert r_del.status_code == 200
            r_status = client.get("/api/voice-profile/me", headers=doctor["headers"])
            assert r_status.json()["enrolled"] is False
    finally:
        app.dependency_overrides.clear()


def test_full_consultation_multi_doctor_add_review_approval_cleanup_and_patient_isolation(tmp_path: Path) -> None:
    """
    Test end-to-end Doctor-Patient consultation workflow:
    - Enroll Dr. Priya & Dr. Arjun
    - Register patient Rahul Sharma (linked portal email)
    - Start consultation -> Add Dr. Arjun mid-consultation without stopping mic -> Live chunk match
    - Complete recording -> Gemini diarization + SpeechBrain voice identity reconciliation
    - Patient blocked BEFORE doctor approval (403 + empty portal)
    - Doctor edits & approves -> temporary audio immediately purged from disk
    - Linked Patient views approved consultation and exports valid PDF; other patient blocked (403)
    """
    _engine, SessionLocal = _create_isolated_db(tmp_path)
    _settings, private_dir = _setup_test_app(
        tmp_path,
        SessionLocal,
        gemini_client=_build_fake_gemini_client(),
        extractor=DeterministicFrequencyExtractor(),
    )

    try:
        with TestClient(app) as client:
            dr_priya = _register_and_auth(client, name="Dr. Priya", email="priya2@clinic.org", role="doctor")
            dr_arjun = _register_and_auth(client, name="Dr. Arjun", email="arjun@clinic.org", role="doctor")
            pt_rahul = _register_and_auth(client, name="Rahul Sharma", email="rahul@patient.org", role="patient")
            pt_other = _register_and_auth(client, name="Other Patient", email="other@patient.org", role="patient")

            # Enroll both doctors
            assert (
                client.post(
                    "/api/voice-profile/enroll",
                    headers=dr_priya["headers"],
                    data={"consent_given": "true"},
                    files={"audio_file": ("p.wav", _make_speech_like_wav(11.0, freq_hz=220.0), "audio/wav")},
                ).status_code
                == 200
            )
            assert (
                client.post(
                    "/api/voice-profile/enroll",
                    headers=dr_arjun["headers"],
                    data={"consent_given": "true"},
                    files={"audio_file": ("a.wav", _make_speech_like_wav(11.0, freq_hz=360.0), "audio/wav")},
                ).status_code
                == 200
            )

            # Register patient & search
            pt_resp = client.post(
                "/api/patients",
                headers=dr_priya["headers"],
                json={
                    "full_name": "Rahul Sharma",
                    "phone": "+91-9876543210",
                    "email": "rahul@patient.org",
                    "preferred_language": "te",
                },
            )
            assert pt_resp.status_code == 201
            patient_id = pt_resp.json()["id"]

            search_resp = client.get("/api/patients?search=987654", headers=dr_priya["headers"])
            assert search_resp.status_code == 200
            assert search_resp.json()["total"] == 1

            # Start consultation
            start_resp = client.post(
                "/api/consultations",
                headers=dr_priya["headers"],
                json={
                    "patient_id": patient_id,
                    "chief_complaint": "Fever and fatigue",
                    "target_language": "en",
                    "patient_consent_given": True,
                },
            )
            assert start_resp.status_code == 201
            consult_id = start_resp.json()["id"]

            # Add Dr. Arjun mid-consultation without interrupting recording
            add_doc_resp = client.post(
                f"/api/consultations/{consult_id}/participants/add-doctor",
                headers=dr_priya["headers"],
                json={"doctor_user_id": dr_arjun["user"]["id"], "joined_at_offset_seconds": 5.5},
            )
            assert add_doc_resp.status_code == 200
            assert len(add_doc_resp.json()["participants"]) == 3

            # Live chunk match checks: Dr. Arjun matched, short chunk rejected, non-doctor marked patient
            chunk_arjun = _make_speech_like_wav(duration_seconds=2.5, freq_hz=360.0)
            c1 = client.post(
                f"/api/consultations/{consult_id}/identify-chunk",
                headers=dr_priya["headers"],
                data={"chunk_index": "0", "start_seconds": "6.0", "end_seconds": "8.5"},
                files={"audio_chunk": ("c0.wav", chunk_arjun, "audio/wav")},
            )
            assert c1.status_code == 200
            assert c1.json()["decision"] == "matched"
            assert c1.json()["matched_doctor_user_id"] == dr_arjun["user"]["id"]

            c_short = client.post(
                f"/api/consultations/{consult_id}/identify-chunk",
                headers=dr_priya["headers"],
                data={"chunk_index": "1"},
                files={"audio_chunk": ("short.wav", _make_speech_like_wav(0.6, freq_hz=220.0), "audio/wav")},
            )
            assert c_short.status_code == 200
            assert c_short.json()["decision"] == "short_chunk_rejected"

            # Complete consultation with full multi-speaker WAV
            full_wav = _make_multi_speaker_wav()
            comp_resp = client.post(
                f"/api/consultations/{consult_id}/complete-recording",
                headers=dr_priya["headers"],
                data={"duration_seconds": "9.0", "target_language": "en", "language_mode": "auto"},
                files={"audio_file": ("consult.wav", full_wav, "audio/wav")},
            )
            assert comp_resp.status_code == 200, comp_resp.text
            detail = comp_resp.json()
            assert detail["status"] == "pending_review"
            assert detail["audio_retained"] is True
            assert len(detail["segments"]) == 3
            assert detail["segments"][0]["speaker_display_name"] == "Dr. Priya"
            assert detail["segments"][1]["speaker_display_name"] == "Patient (Rahul Sharma)"
            assert detail["segments"][2]["speaker_display_name"] == "Dr. Arjun"
            assert detail["segments"][1]["raw_gemini_speaker_label"] == "Speaker 2"
            assert len(detail["versions"]) == 1
            assert detail["versions"][0]["version_type"] == "ai_original"

            # Before approval: patient portal is empty & direct access is 403
            portal_before = client.get("/api/consultations/patient-portal", headers=pt_rahul["headers"])
            assert portal_before.status_code == 200
            assert portal_before.json()["total"] == 0
            assert client.get(f"/api/consultations/{consult_id}", headers=pt_rahul["headers"]).status_code == 403

            # Doctor edits turn #2 -> under_review & draft version v2
            seg2_id = detail["segments"][1]["id"]
            edit_resp = client.patch(
                f"/api/consultations/{consult_id}/segments/{seg2_id}",
                headers=dr_priya["headers"],
                json={"translated_text": "I have had a mild fever for two days."},
            )
            assert edit_resp.status_code == 200
            assert edit_resp.json()["status"] == "under_review"
            assert len(edit_resp.json()["versions"]) == 2

            # Approve & Save -> shared_with_patient + approved snapshot v3 + immediate audio purge
            approve_resp = client.post(
                f"/api/consultations/{consult_id}/approve",
                headers=dr_priya["headers"],
                json={"summary_notes": "Prescribed paracetamol and hydration.", "share_with_patient": True},
            )
            assert approve_resp.status_code == 200
            approved = approve_resp.json()
            assert approved["status"] == "shared_with_patient"
            assert approved["audio_retained"] is False
            assert approved["audio_deleted_at"] is not None
            assert len(approved["versions"]) == 3
            assert list(private_dir.glob("*")) == []

            # Linked patient accesses Patient Portal & exports PDF; unrelated patient remains blocked
            portal_after = client.get("/api/consultations/patient-portal", headers=pt_rahul["headers"])
            assert portal_after.status_code == 200
            assert portal_after.json()["total"] == 1
            assert portal_after.json()["items"][0]["summary_notes"] == "Prescribed paracetamol and hydration."

            pdf_resp = client.get(f"/api/consultations/{consult_id}/export?format=pdf", headers=pt_rahul["headers"])
            assert pdf_resp.status_code == 200
            assert pdf_resp.content.startswith(b"%PDF")

            assert client.get(f"/api/consultations/{consult_id}", headers=pt_other["headers"]).status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_failed_and_abandoned_consultations_purge_temporary_audio(tmp_path: Path) -> None:
    """Verify temp audio files are cleaned immediately when processing fails or consultation is abandoned."""
    _engine, SessionLocal = _create_isolated_db(tmp_path)
    _settings, private_dir = _setup_test_app(
        tmp_path,
        SessionLocal,
        gemini_client=_build_fake_gemini_client(fail_audio=True),
        extractor=DeterministicFrequencyExtractor(),
    )

    try:
        with TestClient(app) as client:
            dr = _register_and_auth(client, name="Dr. Kavya", email="kavya@clinic.org", role="doctor")
            pt = client.post("/api/patients", headers=dr["headers"], json={"full_name": "Kiran Rao"}).json()
            c1 = client.post(
                "/api/consultations",
                headers=dr["headers"],
                json={"patient_id": pt["id"], "patient_consent_given": True},
            ).json()

            fail_resp = client.post(
                f"/api/consultations/{c1['id']}/complete-recording",
                headers=dr["headers"],
                files={"audio_file": ("bad.wav", _make_multi_speaker_wav(), "audio/wav")},
            )
            assert fail_resp.status_code >= 500, f"Got {fail_resp.status_code}: {fail_resp.text}"
            assert list(private_dir.glob("*")) == []

            with SessionLocal() as db:
                row = db.query(Consultation).filter(Consultation.id == c1["id"]).first()
                assert row is not None and row.status == "failed" and row.audio_path is None
                audit = (
                    db.query(ConsultationAuditLog)
                    .filter(ConsultationAuditLog.consultation_id == c1["id"], ConsultationAuditLog.action == "temp_audio_deleted")
                    .first()
                )
                assert audit is not None

            # Abandon consultation
            c2 = client.post(
                "/api/consultations",
                headers=dr["headers"],
                json={"patient_id": pt["id"], "patient_consent_given": True},
            ).json()
            ab_resp = client.post(f"/api/consultations/{c2['id']}/abandon", headers=dr["headers"])
            assert ab_resp.status_code == 200
            with SessionLocal() as db:
                assert db.query(Consultation).filter(Consultation.id == c2["id"]).first().status == "abandoned"
    finally:
        app.dependency_overrides.clear()


def test_production_voice_key_enforcement_readiness_and_gemini_partial_success(tmp_path: Path) -> None:
    """
    Verify:
    1. Production mode rejects missing VOICE_EMBEDDING_KEY cleanly with 503 (never falls back to SECRET_KEY).
    2. /api/health and /api/health/readiness report component statuses cleanly without secrets.
    3. Gemini 503 on secondary text translation preserves successful transcription with partial-success warning.
    """
    _engine, SessionLocal = _create_isolated_db(tmp_path)
    prod_settings = Settings(
        _env_file=None,
        app_env="production",
        secret_key="prod-jwt-secret-key",
        voice_embedding_key="",  # Explicitly missing in production
        gemini_api_key="AIzaSyProdPartialTestKey000",
        gemini_api_version="v1beta",
        gemini_max_retries=0,
        temp_upload_dir=str(tmp_path / "uploads"),
        private_audio_dir=str(tmp_path / "private"),
        output_dir=str(tmp_path / "outputs"),
    )
    for d in (prod_settings.resolved_upload_dir, prod_settings.resolved_conversation_audio_dir, prod_settings.resolved_output_dir):
        d.mkdir(parents=True, exist_ok=True)

    def _override_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        has_inline_audio = any(
            isinstance(part, dict) and ("inlineData" in part or "inline_data" in part)
            for content in body.get("contents", [])
            for part in content.get("parts", [])
        )
        if has_inline_audio:
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "content": {
                                "role": "model",
                                "parts": [
                                    {
                                        "audioTranscription": {
                                            "text": "నాకు జ్వరం ఉంది.",
                                            "languageCode": "te-IN",
                                            "speakerLabel": "spk_1",
                                            "startOffset": "0.0s",
                                            "endOffset": "3.0s",
                                        }
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        # Simulate transient 503 outage for secondary translation/romanization
        return httpx.Response(503, json={"error": {"message": "Temporarily unavailable"}})

    from google import genai
    from google.genai import types

    partial_gemini = genai.Client(
        api_key="AIzaSyProdPartialTestKey000",
        http_options=types.HttpOptions(
            api_version="v1beta",
            httpx_client=httpx.Client(transport=httpx.MockTransport(handler)),
        ),
    )

    app.dependency_overrides[get_settings] = lambda: prod_settings
    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_client_factory] = lambda: (lambda _s: partial_gemini)
    app.dependency_overrides[get_voice_extractor_factory] = lambda: (lambda _s: DeterministicFrequencyExtractor())

    try:
        with TestClient(app) as client:
            health = client.get("/api/health").json()
            assert health["status"] == "healthy"
            assert health["voice_embedding_key_configured"] is False
            assert health["voice_identification_ready"] is False
            assert "pytorch_available" in health
            assert "speechbrain_available" in health

            readiness = client.get("/api/health/readiness").json()
            assert readiness["backend_status"] == "healthy"
            assert readiness["voice_status"] in {"degraded", "unavailable"}
            assert "voice_embedding_key_configured" in readiness

            dr = _register_and_auth(client, name="Dr. Elena", email="elena@clinic.org", role="doctor")
            r_missing_key = client.post(
                "/api/voice-profile/enroll",
                headers=dr["headers"],
                data={"consent_given": "true"},
                files={"audio_file": ("voice.wav", _make_speech_like_wav(11.0), "audio/wav")},
            )
            assert r_missing_key.status_code == 503
            assert "VOICE_EMBEDDING_KEY" in r_missing_key.json()["detail"]

            # Enable VOICE_EMBEDDING_KEY cleanly for consultation partial-success check
            prod_settings.voice_embedding_key = "dedicated-production-voiceprint-key"
            pt = client.post("/api/patients", headers=dr["headers"], json={"full_name": "Sita Devi"}).json()
            consult = client.post(
                "/api/consultations",
                headers=dr["headers"],
                json={"patient_id": pt["id"], "target_language": "en", "patient_consent_given": True},
            ).json()

            res = client.post(
                f"/api/consultations/{consult['id']}/complete-recording",
                headers=dr["headers"],
                data={"duration_seconds": "4.0", "target_language": "en"},
                files={"audio_file": ("clip.wav", _make_multi_speaker_wav(), "audio/wav")},
            )
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["status"] == "pending_review"
            assert len(body["segments"]) == 1
            assert body["segments"][0]["original_text"] == "నాకు జ్వరం ఉంది."
            assert "translation failed" in (body["warning_message"] or "").lower()
    finally:
        app.dependency_overrides.clear()


def test_speechbrain_voxceleb_resolution_and_prod_cors_origins() -> None:
    """Verify nonexistent spkrec-ecapa-tdnn remaps to spkrec-ecapa-voxceleb, resolves local cache, and allows Render frontend CORS."""
    from services.voice_embedding_service import SpeechBrainEcapaExtractor

    stale_settings = Settings(
        _env_file=None,
        app_env="production",
        speechbrain_model_source="speechbrain/spkrec-ecapa-tdnn",
        cors_origins="https://custom.example.com",
    )
    assert stale_settings.effective_speechbrain_model_source == "speechbrain/spkrec-ecapa-voxceleb"
    assert "https://voice-text-ai-smym.onrender.com" in stale_settings.cors_origins_list
    assert "https://custom.example.com" in stale_settings.cors_origins_list

    extractor = SpeechBrainEcapaExtractor(stale_settings)
    assert extractor.model_name == "speechbrain/spkrec-ecapa-voxceleb"
    diag = SpeechBrainEcapaExtractor.get_runtime_diagnostics(stale_settings)
    assert diag["voice_model_source"] == "speechbrain/spkrec-ecapa-voxceleb"
    assert diag["voice_model_cache_ready"] is True


def test_cors_preflight_401_and_authenticated_voice_and_consultation_routes(tmp_path: Path) -> None:
    """Verify OPTIONS preflight and authenticated GET/POST routes carry expected CORS headers and status codes."""
    _engine, SessionLocal = _create_isolated_db(tmp_path)
    _setup_test_app(
        tmp_path,
        SessionLocal,
        gemini_client=_build_fake_gemini_client(),
        extractor=DeterministicFrequencyExtractor(),
    )
    origin = "http://localhost:5173"

    try:
        with TestClient(app) as client:
            for method, path in (
                ("POST", "/api/voice-profile/enroll"),
                ("GET", "/api/voice-profile/me"),
                ("GET", "/api/consultations"),
            ):
                opt = client.options(
                    path,
                    headers={
                        "Origin": origin,
                        "Access-Control-Request-Method": method,
                        "Access-Control-Request-Headers": "authorization,content-type",
                    },
                )
                assert opt.status_code == 200, f"OPTIONS {path} failed: {opt.status_code}"
                assert opt.headers.get("access-control-allow-origin") == origin

            # Unauthenticated calls return 401 WITH CORS headers
            unauth = client.get("/api/voice-profile/me", headers={"Origin": origin})
            assert unauth.status_code == 401
            assert unauth.headers.get("access-control-allow-origin") == origin

            # Authenticated doctor calls return 200 WITH CORS headers
            dr = _register_and_auth(client, name="Dr. Cors", email="cors@clinic.org", role="doctor")
            me = client.get("/api/voice-profile/me", headers={**dr["headers"], "Origin": origin})
            assert me.status_code == 200
            assert me.headers.get("access-control-allow-origin") == origin

            cons = client.get("/api/consultations", headers={**dr["headers"], "Origin": origin})
            assert cons.status_code == 200
            assert cons.headers.get("access-control-allow-origin") == origin
    finally:
        app.dependency_overrides.clear()


def test_voice_cache_diagnostics_and_corrupted_clipped_audio_validation(tmp_path: Path) -> None:
    """Verify _is_cache_complete rejects incomplete dirs and audio preprocessing catches corrupt/clipped/long audio."""
    from services.voice_embedding_service import (
        AudioQualityError,
        SpeechBrainEcapaExtractor,
        decode_audio_bytes_to_pcm,
        validate_enrollment_audio,
    )
    import pytest

    incomplete_dir = tmp_path / "incomplete_cache"
    incomplete_dir.mkdir()
    (incomplete_dir / "hyperparams.yaml").write_text("n_mels: 80\n", encoding="utf-8")
    assert SpeechBrainEcapaExtractor._is_cache_complete(incomplete_dir) is False

    (incomplete_dir / "embedding_model.ckpt").write_bytes(b"weights")
    assert SpeechBrainEcapaExtractor._is_cache_complete(incomplete_dir) is True

    settings = Settings(_env_file=None)
    # Corrupted bytes raise AudioQualityError cleanly
    with pytest.raises(AudioQualityError):
        decode_audio_bytes_to_pcm(b"NOT_A_WAV_FILE", "wav")

    # Exceeding 15s enrollment ceiling raises AudioQualityError cleanly
    long_wav = decode_audio_bytes_to_pcm(_make_speech_like_wav(16.2, freq_hz=220.0), "wav")
    with pytest.raises(AudioQualityError, match="exceeds"):
        validate_enrollment_audio(long_wav, settings)

    # Heavily clipped square-like audio raises AudioQualityError cleanly
    clipped_wav = decode_audio_bytes_to_pcm(_make_speech_like_wav(11.0, amplitude=2.0), "wav")
    with pytest.raises(AudioQualityError, match="distorted or clipped"):
        validate_enrollment_audio(clipped_wav, settings)




