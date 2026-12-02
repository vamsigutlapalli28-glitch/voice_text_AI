"""Level 9 tests: security checks, secret isolation, error handling, and full integration flow."""

from datetime import datetime, timedelta, timezone
import io
import json
from pathlib import Path
from types import SimpleNamespace
import wave

from fastapi.testclient import TestClient
import httpx
from jose import jwt
import openai
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from api.transcription import get_client_factory
from config import Settings, get_settings
from database.db import Base, get_db
from main import app

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
FRONTEND_DIR = PROJECT_ROOT / "frontend"


def _make_wav_bytes(duration_seconds: float = 1.0, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(duration_seconds * sample_rate))
    return buf.getvalue()


def _create_isolated_db(tmp_path: Path):
    db_file = tmp_path / "level9_integration.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    return engine, SessionLocal


def _setup_overrides(tmp_path: Path, SessionLocal, fake_client=None, secret_key="level9-secret-key"):
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    test_settings = Settings(
        secret_key=secret_key,
        openai_api_key="sk-test-never-leak-this-secret",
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
    if fake_client is not None:
        app.dependency_overrides[get_client_factory] = lambda: (lambda _s: fake_client)
    return test_settings


def test_architecture_rules_no_offline_models_or_frontend_secrets() -> None:
    """Verify online-only dependencies, no CSS frameworks, and zero secrets in frontend."""
    req_text = (BACKEND_DIR / "requirements.txt").read_text(encoding="utf-8").lower()
    for forbidden_pkg in ("faster-whisper", "openai-whisper", "vosk", "speechrecognition", "pocketsphinx"):
        assert forbidden_pkg not in req_text

    pkg_json = json.loads((FRONTEND_DIR / "package.json").read_text(encoding="utf-8"))
    all_deps = {**pkg_json.get("dependencies", {}), **pkg_json.get("devDependencies", {})}
    for forbidden_css in ("tailwindcss", "bootstrap", "@mui/material"):
        assert forbidden_css not in all_deps

    for src_file in (FRONTEND_DIR / "src").rglob("*"):
        if src_file.is_file() and src_file.suffix in {".js", ".jsx", ".css", ".html"}:
            content = src_file.read_text(encoding="utf-8")
            assert "OPENAI_API_KEY" not in content
            assert "sk-proj-" not in content


def test_jwt_tampering_expiration_and_cors_rejection(tmp_path: Path) -> None:
    """Verify invalid/expired JWTs are rejected and untrusted CORS origins are blocked."""
    engine, SessionLocal = _create_isolated_db(tmp_path)
    settings = _setup_overrides(tmp_path, SessionLocal)
    try:
        expired_token = jwt.encode(
            {
                "sub": "1",
                "tv": 0,
                "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
            },
            settings.secret_key,
            algorithm=settings.jwt_algorithm,
        )
        tampered_token = jwt.encode(
            {
                "sub": "1",
                "tv": 0,
                "exp": int((datetime.now(timezone.utc) + timedelta(minutes=10)).timestamp()),
            },
            "wrong-signing-key",
            algorithm=settings.jwt_algorithm,
        )

        with TestClient(app) as client:
            assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_token}"}).status_code == 401
            assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tampered_token}"}).status_code == 401
            assert client.get("/api/auth/me", headers={"Authorization": "Basic abc123"}).status_code == 401

            cors_resp = client.options(
                "/api/health",
                headers={
                    "Origin": "https://untrusted.example.com",
                    "Access-Control-Request-Method": "GET",
                },
            )
            assert cors_resp.headers.get("access-control-allow-origin") is None
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_openai_error_handling_never_leaks_api_key(tmp_path: Path) -> None:
    """Verify upstream OpenAI exceptions map cleanly without leaking secrets."""
    engine, SessionLocal = _create_isolated_db(tmp_path)
    req = httpx.Request("POST", "https://api.openai.com/v1/audio/transcriptions")

    for exc_factory, expected_status in (
        (lambda: openai.AuthenticationError("bad key", response=httpx.Response(401, request=req), body=None), 502),
        (lambda: openai.APITimeoutError(request=req), 504),
        (lambda: openai.APIConnectionError(request=req), 502),
        (lambda: openai.BadRequestError("invalid audio", response=httpx.Response(400, request=req), body=None), 400),
    ):
        def _raise(**_kwargs):
            raise exc_factory()

        fake_client = SimpleNamespace(audio=SimpleNamespace(transcriptions=SimpleNamespace(create=_raise)))
        settings = _setup_overrides(tmp_path, SessionLocal, fake_client=fake_client)

        with TestClient(app) as client:
            resp = client.post(
                "/api/transcribe",
                files={"file": ("clip.wav", _make_wav_bytes(), "audio/wav")},
            )
        assert resp.status_code == expected_status
        assert settings.openai_api_key not in resp.text

    app.dependency_overrides.clear()
    engine.dispose()


def test_full_end_to_end_backend_lifecycle_and_sqli_safety(tmp_path: Path) -> None:
    """End-to-end flow: register -> login -> transcribe -> analyze -> translate -> export -> stats -> delete -> logout."""
    engine, SessionLocal = _create_isolated_db(tmp_path)

    def fake_transcribe(**_kwargs):
        return SimpleNamespace(
            text="voice text ai integration test transcript",
            languages=[SimpleNamespace(code="en")],
        )

    def fake_chat(**kwargs):
        if kwargs.get("response_format") == {"type": "json_object"}:
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content=json.dumps(
                                {
                                    "formatted_text": "VoiceText AI integration test transcript.",
                                    "summary": "Integration test verification.",
                                    "keywords": ["VoiceText AI", "integration"],
                                }
                            )
                        )
                    )
                ]
            )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="వాయిస్ టెక్స్ట్ ఏఐ ఇంటిగ్రేషన్ పరీక్ష."))]
        )

    fake_client = SimpleNamespace(
        audio=SimpleNamespace(transcriptions=SimpleNamespace(create=fake_transcribe)),
        chat=SimpleNamespace(completions=SimpleNamespace(create=fake_chat)),
    )
    _setup_overrides(tmp_path, SessionLocal, fake_client=fake_client)

    try:
        with TestClient(app) as client:
            reg = client.post(
                "/api/auth/register",
                json={"name": "E2E User", "email": "e2e@example.com", "password": "SecurePass123!"},
            )
            assert reg.status_code == 201

            login = client.post(
                "/api/auth/login",
                json={"email": "e2e@example.com", "password": "SecurePass123!"},
            )
            assert login.status_code == 200
            headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

            # Transcribe & persist
            tr = client.post(
                "/api/transcribe",
                headers=headers,
                files={"file": ("e2e.wav", _make_wav_bytes(2.0), "audio/wav")},
            )
            assert tr.status_code == 200
            tid = tr.json()["id"]

            # Analyze & Translate
            assert client.post(
                "/api/analyze",
                headers=headers,
                json={"text": tr.json()["transcript_text"], "transcription_id": tid},
            ).status_code == 200

            assert client.post(
                "/api/translate",
                headers=headers,
                json={"text": "VoiceText AI integration test transcript.", "target_language": "te", "transcription_id": tid},
            ).status_code == 200

            # SQL injection attempt in search query returns 0 rows safely
            sqli = client.get("/api/transcriptions?search=' OR 1=1; --", headers=headers)
            assert sqli.status_code == 200
            assert sqli.json()["total"] == 0

            # Export PDF
            pdf = client.get(f"/api/transcriptions/{tid}/export?format=pdf", headers=headers)
            assert pdf.status_code == 200
            assert pdf.content.startswith(b"%PDF-")

            # Dashboard stats
            stats = client.get("/api/dashboard/stats", headers=headers).json()
            assert stats["total_transcriptions"] == 1
            assert stats["total_audio_seconds"] == 2.0

            # Delete & verify stats reconciled
            assert client.delete(f"/api/transcriptions/{tid}", headers=headers).status_code == 200
            assert client.get("/api/dashboard/stats", headers=headers).json()["total_transcriptions"] == 0

            # Logout invalidates JWT
            assert client.post("/api/auth/logout", headers=headers).status_code == 200
            assert client.get("/api/dashboard/stats", headers=headers).status_code == 401
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
