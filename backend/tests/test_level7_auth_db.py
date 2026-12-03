"""Level 7 tests: Alembic migrations, bcrypt/JWT auth, user isolation, history, and stats."""

import io
from pathlib import Path
from types import SimpleNamespace
import wave

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from api.transcription import get_client_factory
from config import Settings, get_settings
from database.db import Base, get_db
from database.models import User
from main import app


def _make_wav_bytes(duration_seconds: float = 0.5, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(duration_seconds * sample_rate))
    return buf.getvalue()


def _create_isolated_db(tmp_path: Path):
    db_file = tmp_path / "test_voicetext.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    TestingSessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    return engine, TestingSessionLocal


def _setup_overrides(tmp_path: Path, TestingSessionLocal, fake_client=None):
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    test_settings = Settings(
        secret_key="level7-test-secret-key-do-not-use-in-prod",
        gemini_api_key="AIzaSyTestValidGeminiKey",
        temp_upload_dir=str(upload_dir),
        output_dir=str(output_dir),
    )

    def _override_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_db] = _override_db
    if fake_client is not None:
        app.dependency_overrides[get_client_factory] = lambda: (lambda _s: fake_client)


def test_alembic_upgrade_and_downgrade(tmp_path: Path) -> None:
    """Verify Alembic initial migration runs upgrade and downgrade cleanly."""
    alembic_db = tmp_path / "alembic_verify.db"
    cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{alembic_db}")

    command.upgrade(cfg, "head")
    assert alembic_db.exists()
    command.downgrade(cfg, "base")


def test_register_login_profile_settings_and_logout_invalidation(tmp_path: Path) -> None:
    """Verify bcrypt hashing, JWT auth, profile updates, and logout token invalidation."""
    engine, SessionLocal = _create_isolated_db(tmp_path)
    _setup_overrides(tmp_path, SessionLocal)
    try:
        with TestClient(app) as client:
            reg = client.post(
                "/api/auth/register",
                json={"name": "Asha Rao", "email": "Asha@Example.com", "password": "StrongPassword123!"},
            )
            assert reg.status_code == 201
            reg_data = reg.json()
            token = reg_data["access_token"]
            assert reg_data["user"]["email"] == "asha@example.com"
            assert "password_hash" not in reg_data["user"]

            # Verify password stored as bcrypt hash, not plaintext
            with SessionLocal() as db:
                stored_user = db.query(User).filter(User.email == "asha@example.com").first()
                assert stored_user is not None
                assert stored_user.password_hash != "StrongPassword123!"
                assert stored_user.password_hash.startswith("$2")

            # Duplicate email rejected
            dup = client.post(
                "/api/auth/register",
                json={"name": "Asha", "email": "asha@example.com", "password": "StrongPassword123!"},
            )
            assert dup.status_code == 409

            # Wrong password rejected
            bad_login = client.post(
                "/api/auth/login",
                json={"email": "asha@example.com", "password": "WrongPassword"},
            )
            assert bad_login.status_code == 401

            # Valid login
            login = client.post(
                "/api/auth/login",
                json={"email": "asha@example.com", "password": "StrongPassword123!"},
            )
            assert login.status_code == 200
            token = login.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}"}

            # Fetch & update profile settings
            me = client.get("/api/auth/me", headers=headers)
            assert me.status_code == 200
            assert me.json()["preferred_language"] == "auto"

            updated = client.patch(
                "/api/auth/me",
                headers=headers,
                json={
                    "name": "Asha K.",
                    "preferred_language": "te",
                    "theme_preference": "midnight-indigo",
                    "default_model": "gemini-3.5-transcribe",
                },
            )
            assert updated.status_code == 200
            assert updated.json()["name"] == "Asha K."
            assert updated.json()["preferred_language"] == "te"
            assert updated.json()["theme_preference"] == "midnight-indigo"

            # Logout invalidates previously issued JWT
            out = client.post("/api/auth/logout", headers=headers)
            assert out.status_code == 200

            after_logout = client.get("/api/auth/me", headers=headers)
            assert after_logout.status_code == 401
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_user_transcript_persistence_isolation_search_and_delete(tmp_path: Path) -> None:
    """Verify private transcript ownership, filters, dashboard stats, and safe deletion."""
    import json

    engine, SessionLocal = _create_isolated_db(tmp_path)

    def fake_generate_content(**kwargs):
        cfg = kwargs.get("config")
        at_cfg = getattr(cfg, "audio_transcription_config", None) if cfg else None
        lang_codes = getattr(at_cfg, "language_codes", None) or []
        prompt = str(kwargs.get("contents", [""])[0])
        if "te" in lang_codes or "(te)" in prompt:
            payload = {"transcript_text": "నమస్కారం వాయిస్ టెక్స్ట్", "detected_language_code": "te", "segments": []}
        else:
            payload = {"transcript_text": "Quarterly architecture review meeting", "detected_language_code": "en", "segments": []}
        return SimpleNamespace(text=json.dumps(payload))

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate_content))
    _setup_overrides(tmp_path, SessionLocal, fake_client=fake_client)

    try:
        with TestClient(app) as client:
            # Protected endpoints require authentication
            assert client.get("/api/transcriptions").status_code == 401
            assert client.get("/api/dashboard/stats").status_code == 401

            # Register User A and User B
            user_a = client.post(
                "/api/auth/register",
                json={"name": "User A", "email": "usera@example.com", "password": "Password123!"},
            ).json()
            user_b = client.post(
                "/api/auth/register",
                json={"name": "User B", "email": "userb@example.com", "password": "Password123!"},
            ).json()
            headers_a = {"Authorization": f"Bearer {user_a['access_token']}"}
            headers_b = {"Authorization": f"Bearer {user_b['access_token']}"}

            # User A transcribes English and Telugu clips
            t1 = client.post(
                "/api/transcribe",
                headers=headers_a,
                files={"file": ("meeting.wav", _make_wav_bytes(1.0), "audio/wav")},
                data={"language": "en"},
            )
            assert t1.status_code == 200
            id1 = t1.json()["id"]
            assert isinstance(id1, int)

            t2 = client.post(
                "/api/transcribe",
                headers=headers_a,
                files={"file": ("telugu_note.wav", _make_wav_bytes(2.0), "audio/wav")},
                data={"language": "te"},
            )
            assert t2.status_code == 200
            id2 = t2.json()["id"]

            # User A history & filtering
            all_a = client.get("/api/transcriptions", headers=headers_a).json()
            assert all_a["total"] == 2

            filtered_lang = client.get("/api/transcriptions?language=te", headers=headers_a).json()
            assert filtered_lang["total"] == 1
            assert filtered_lang["items"][0]["id"] == id2

            filtered_search = client.get("/api/transcriptions?search=architecture", headers=headers_a).json()
            assert filtered_search["total"] == 1
            assert filtered_search["items"][0]["id"] == id1

            # User B cannot view or delete User A's transcripts
            assert client.get("/api/transcriptions", headers=headers_b).json()["total"] == 0
            assert client.get(f"/api/transcriptions/{id1}", headers=headers_b).status_code == 404
            assert client.delete(f"/api/transcriptions/{id1}", headers=headers_b).status_code == 404

            # User A dashboard stats reflect real aggregated metrics
            stats_a = client.get("/api/dashboard/stats", headers=headers_a).json()
            assert stats_a["total_transcriptions"] == 2
            assert stats_a["total_audio_seconds"] == 3.0
            assert stats_a["language_count"] == 2

            # User A deletes id1 and stats reconcile
            del_resp = client.delete(f"/api/transcriptions/{id1}", headers=headers_a)
            assert del_resp.status_code == 200
            assert client.get(f"/api/transcriptions/{id1}", headers=headers_a).status_code == 404

            stats_after = client.get("/api/dashboard/stats", headers=headers_a).json()
            assert stats_after["total_transcriptions"] == 1
            assert stats_after["total_audio_seconds"] == 2.0
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
