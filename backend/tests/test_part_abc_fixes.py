"""Part C tests for registration fixes, database unavailable handling, and Romanized transliteration."""

import json
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from api.transliteration import get_translit_client_factory
from config import Settings, get_settings
from database.db import Base, get_db
from database.models import User
from main import app


def _create_isolated_db(tmp_path: Path):
    db_file = tmp_path / "part_abc_test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    return engine, SessionLocal


def _setup_overrides(tmp_path: Path, SessionLocal, translit_client=None):
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    test_settings = Settings(
        secret_key="part-abc-test-secret",
        openai_api_key="sk-test-valid-key",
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
    if translit_client is not None:
        app.dependency_overrides[get_translit_client_factory] = lambda: (lambda _s: translit_client)


def test_registration_valid_duplicate_and_whitespace_name(tmp_path: Path) -> None:
    """Test 1 & 2: valid registration, exact duplicate email message, and no partial records."""
    engine, SessionLocal = _create_isolated_db(tmp_path)
    _setup_overrides(tmp_path, SessionLocal)
    try:
        with TestClient(app) as client:
            ok = client.post(
                "/api/auth/register",
                json={"name": "  Kiran Kumar ", "email": "Kiran@Example.com", "password": "Password123!"},
            )
            assert ok.status_code == 201
            assert ok.json()["user"]["name"] == "Kiran Kumar"
            assert ok.json()["user"]["email"] == "kiran@example.com"

            dup = client.post(
                "/api/auth/register",
                json={"name": "Kiran", "email": "kiran@example.com", "password": "Password123!"},
            )
            assert dup.status_code == 409
            assert dup.json()["detail"] == "An account with this email already exists."

            blank_name = client.post(
                "/api/auth/register",
                json={"name": "   ", "email": "blank@example.com", "password": "Password123!"},
            )
            assert blank_name.status_code == 422

        with SessionLocal() as db:
            assert db.query(User).count() == 1
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_registration_when_database_unavailable_returns_503(tmp_path: Path) -> None:
    """Test 5: Database unavailable returns HTTP 503 cleanly with CORS headers."""
    class _FailingSession:
        def query(self, *_args, **_kwargs):
            raise OperationalError("SELECT 1", {}, Exception("PostgreSQL down"))

        def rollback(self):
            pass

        def close(self):
            pass

    def _broken_db():
        yield _FailingSession()

    app.dependency_overrides[get_db] = _broken_db
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/api/auth/register",
                headers={"Origin": "http://localhost:5173"},
                json={"name": "Test User", "email": "test@example.com", "password": "Password123!"},
            )
        assert resp.status_code == 503
        assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
        assert "Database service is currently unavailable" in resp.json()["detail"]
    finally:
        app.dependency_overrides.clear()


def test_transliteration_telugu_hindi_tamil_kannada_and_unsupported(tmp_path: Path) -> None:
    """Tests 6-9: Dedicated Romanized transliteration for Telugu, Hindi, Tamil, Kannada, plus error handling."""
    engine, SessionLocal = _create_isolated_db(tmp_path)

    expected_map = {
        "నేను బాగున్నాను": "Nenu bagunnanu",
        "नमस्ते, मैं ठीक हूँ 2026!": "Namaste, main theek hoon 2026!",
        "வணக்கம், நான் நலமாக இருக்கிறேன்.": "Vanakkam, naan nalamaaga irukkiren.",
        "ನಮಸ್ಕಾರ, ನಾನು ಚೆನ್ನಾಗಿದ್ದೇನೆ.": "Namaskara, nanu chennagiddene.",
    }

    captured_calls = []

    def fake_translit_create(**kwargs):
        captured_calls.append(kwargs)
        user_msg = kwargs["messages"][1]["content"]
        romanized = expected_map[user_msg]
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps({"romanized_text": romanized})))]
        )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_translit_create)))
    _setup_overrides(tmp_path, SessionLocal, translit_client=fake_client)

    try:
        with TestClient(app) as client:
            langs = client.get("/api/transliterate/languages")
            assert langs.status_code == 200
            assert langs.json()["total"] == 8

            cases = [
                ("te", "Telugu", "నేను బాగున్నాను", "Nenu bagunnanu"),
                ("hi-roman", "Hindi", "नमस्ते, मैं ठीक हूँ 2026!", "Namaste, main theek hoon 2026!"),
                ("ta", "Tamil", "வணக்கம், நான் நலமாக இருக்கிறேன்.", "Vanakkam, naan nalamaaga irukkiren."),
                ("Kannada (Roman)", "Kannada", "ನಮಸ್ಕಾರ, ನಾನು ಚೆನ್ನಾಗಿದ್ದೇನೆ.", "Namaskara, nanu chennagiddene."),
            ]

            for lang_input, expected_name, native_text, expected_roman in cases:
                resp = client.post(
                    "/api/transliterate",
                    json={"text": native_text, "language": lang_input},
                )
                assert resp.status_code == 200
                data = resp.json()
                assert data["language_name"] == expected_name
                assert data["original_text"] == native_text
                assert data["romanized_text"] == expected_roman

            # Verify system prompt explicitly forbids meaning translation
            assert "NEVER translate the meaning into English" in captured_calls[0]["messages"][0]["content"]

            # Unsupported language yields clear HTTP 400
            bad = client.post(
                "/api/transliterate",
                json={"text": "Bonjour", "language": "fr"},
            )
            assert bad.status_code == 400
            assert "not supported" in bad.json()["detail"].lower()
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
