"""Level 8 tests: translation, AI analysis, TXT/PDF/DOCX exports, and duration analytics."""

import io
import json
from pathlib import Path
from types import SimpleNamespace
import wave

from docx import Document
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from api.transcription import get_client_factory
from config import Settings, get_settings
from database.db import Base, get_db
from main import app


def _make_wav_bytes(duration_seconds: float = 1.0, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(duration_seconds * sample_rate))
    return buf.getvalue()


def _create_isolated_db(tmp_path: Path):
    db_file = tmp_path / "level8_test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    return engine, SessionLocal


def _setup_overrides(tmp_path: Path, SessionLocal, fake_client, openai_key: str = "sk-test-valid-key"):
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    test_settings = Settings(
        secret_key="level8-test-secret-key",
        openai_api_key=openai_key,
        temp_upload_dir=str(upload_dir),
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
    app.dependency_overrides[get_client_factory] = lambda: (lambda _s: fake_client)


def test_translation_analysis_persistence_and_exports(tmp_path: Path) -> None:
    """Verify translation, punctuation/summary/keywords analysis, TXT/PDF/DOCX export, and stats."""
    engine, SessionLocal = _create_isolated_db(tmp_path)

    def fake_transcribe(**_kwargs):
        return SimpleNamespace(
            text="hello everyone welcome to voicetext ai meeting",
            duration=3.5,
            segments=[
                SimpleNamespace(
                    id="seg_0",
                    start=0.0,
                    end=3.5,
                    text="hello everyone welcome to voicetext ai meeting",
                    speaker="A",
                )
            ],
        )

    def fake_chat(**kwargs):
        if kwargs.get("response_format") == {"type": "json_object"}:
            content = json.dumps(
                {
                    "formatted_text": "Hello everyone. Welcome to VoiceText AI meeting.",
                    "summary": "A brief welcome to the VoiceText AI meeting.",
                    "keywords": ["VoiceText AI", "meeting", "welcome"],
                }
            )
        else:
            content = "అందరికీ నమస్కారం. వాయిస్ టెక్స్ట్ ఏఐ సమావేశానికి స్వాగతం."
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])

    fake_client = SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=fake_transcribe)),
        chat=SimpleNamespace(completions=SimpleNamespace(create=fake_chat)),
    )
    _setup_overrides(tmp_path, SessionLocal, fake_client)

    try:
        with TestClient(app) as client:
            reg_a = client.post(
                "/api/auth/register",
                json={"name": "Owner", "email": "owner@example.com", "password": "Password123!"},
            ).json()
            reg_b = client.post(
                "/api/auth/register",
                json={"name": "Other", "email": "other@example.com", "password": "Password123!"},
            ).json()
            headers_a = {"Authorization": f"Bearer {reg_a['access_token']}"}
            headers_b = {"Authorization": f"Bearer {reg_b['access_token']}"}

            # Diarized transcription
            tr = client.post(
                "/api/transcribe",
                headers=headers_a,
                files={"file": ("team_sync.wav", _make_wav_bytes(3.5), "audio/wav")},
                data={"model": "gpt-4o-transcribe-diarize"},
            )
            assert tr.status_code == 200
            tr_data = tr.json()
            assert tr_data["supports_diarization"] is True
            assert tr_data["supports_timestamps"] is True
            tid = tr_data["id"]

            # Analyze (punctuation + summary + keywords) & persist to DB
            an = client.post(
                "/api/analyze",
                headers=headers_a,
                json={
                    "text": tr_data["transcript_text"],
                    "transcription_id": tid,
                    "include_punctuation": True,
                    "include_summary": True,
                    "include_keywords": True,
                },
            )
            assert an.status_code == 200
            an_data = an.json()
            assert an_data["formatted_text"] == "Hello everyone. Welcome to VoiceText AI meeting."
            assert an_data["keywords"] == ["VoiceText AI", "meeting", "welcome"]

            # Translate English -> Telugu & persist to DB
            tl = client.post(
                "/api/translate",
                headers=headers_a,
                json={
                    "text": an_data["formatted_text"],
                    "source_language": "en",
                    "target_language": "te",
                    "transcription_id": tid,
                },
            )
            assert tl.status_code == 200
            assert tl.json()["target_language_name"] == "Telugu"
            assert "నమస్కారం" in tl.json()["translated_text"]

            # Cross-user authorization check on saved translate & export
            assert (
                client.post(
                    "/api/translate",
                    headers=headers_b,
                    json={"text": "hi", "target_language": "te", "transcription_id": tid},
                ).status_code
                == 404
            )
            assert client.get(f"/api/transcriptions/{tid}/export?format=pdf", headers=headers_b).status_code == 404

            # Export saved transcript in TXT, PDF, DOCX
            txt_resp = client.get(f"/api/transcriptions/{tid}/export?format=txt", headers=headers_a)
            assert txt_resp.status_code == 200
            assert "Hello everyone. Welcome to VoiceText AI meeting." in txt_resp.text
            assert "VoiceText AI, meeting, welcome" in txt_resp.text

            pdf_resp = client.get(f"/api/transcriptions/{tid}/export?format=pdf", headers=headers_a)
            assert pdf_resp.status_code == 200
            assert pdf_resp.headers["content-type"] == "application/pdf"
            assert pdf_resp.content.startswith(b"%PDF-")

            docx_resp = client.get(f"/api/transcriptions/{tid}/export?format=docx", headers=headers_a)
            assert docx_resp.status_code == 200
            doc = Document(io.BytesIO(docx_resp.content))
            full_doc_text = "\n".join(p.text for p in doc.paragraphs)
            assert "Hello everyone. Welcome to VoiceText AI meeting." in full_doc_text
            assert "A brief welcome to the VoiceText AI meeting." in full_doc_text

            # Enhanced audio duration & model usage analytics
            stats = client.get("/api/dashboard/stats", headers=headers_a).json()
            assert stats["average_audio_seconds"] == 3.5
            assert stats["longest_audio_seconds"] == 3.5
            assert stats["model_usage"][0]["model"] == "gpt-4o-transcribe-diarize"
            assert len(stats["daily_activity"]) == 1
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_direct_payload_export_endpoint(tmp_path: Path) -> None:
    """Verify POST /api/export generates TXT, PDF, and DOCX cleanly."""
    engine, SessionLocal = _create_isolated_db(tmp_path)
    _setup_overrides(tmp_path, SessionLocal, SimpleNamespace())
    try:
        with TestClient(app) as client:
            for fmt, prefix in (("txt", b"VoiceText AI"), ("pdf", b"%PDF-"), ("docx", b"PK")):
                resp = client.post(
                    "/api/export",
                    json={
                        "format": fmt,
                        "filename": "demo.mp3",
                        "transcript_text": "Direct export verification text.",
                    },
                )
                assert resp.status_code == 200
                assert resp.content.startswith(prefix)
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
