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


def _setup_overrides(tmp_path: Path, SessionLocal, fake_client, gemini_key: str = "AIzaSyTestValidGeminiKey"):
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    test_settings = Settings(
        secret_key="level8-test-secret-key",
        gemini_api_key=gemini_key,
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

    called_models = []

    def fake_generate_content(**kwargs):
        called_models.append(kwargs.get("model"))
        contents = kwargs.get("contents")
        if isinstance(contents, list):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "transcript_text": "hello everyone welcome to voicetext ai meeting",
                        "detected_language_code": "en",
                        "duration_seconds": 3.5,
                        "segments": [
                            {
                                "start": 0.0,
                                "end": 3.5,
                                "speaker": "A",
                                "text": "hello everyone welcome to voicetext ai meeting",
                            }
                        ],
                    }
                )
            )
        config = kwargs.get("config")
        if getattr(config, "response_mime_type", None) == "application/json":
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "formatted_text": "Hello everyone. Welcome to VoiceText AI meeting.",
                        "summary": "A brief welcome to the VoiceText AI meeting.",
                        "keywords": ["VoiceText AI", "meeting", "welcome"],
                    }
                )
            )
        return SimpleNamespace(text="అందరికీ నమస్కారం. వాయిస్ టెక్స్ట్ ఏఐ సమావేశానికి స్వాగతం.")

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate_content))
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

            tr = client.post(
                "/api/transcribe",
                headers=headers_a,
                files={"file": ("team_sync.wav", _make_wav_bytes(3.5), "audio/wav")},
                data={"model": "gemini-3.5-transcribe"},
            )
            assert tr.status_code == 200
            tr_data = tr.json()
            assert tr_data["supports_diarization"] is True
            assert tr_data["supports_timestamps"] is True
            tid = tr_data["id"]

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

            assert called_models == [
                "gemini-3.5-transcribe",
                "gemini-3.8-flash",
                "gemini-3.8-flash",
            ]

            assert (
                client.post(
                    "/api/translate",
                    headers=headers_b,
                    json={"text": "hi", "target_language": "te", "transcription_id": tid},
                ).status_code
                == 404
            )
            assert client.get(f"/api/transcriptions/{tid}/export?format=pdf", headers=headers_b).status_code == 404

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

            stats = client.get("/api/dashboard/stats", headers=headers_a).json()
            assert stats["average_audio_seconds"] == 3.5
            assert stats["longest_audio_seconds"] == 3.5
            assert stats["model_usage"][0]["model"] == "gemini-3.5-transcribe"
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
