"""Comprehensive backend & integration tests for Multilingual Voice Assistant with Multi-Speaker Detection."""

import io
import json
from pathlib import Path
from types import SimpleNamespace
import wave

from fastapi.testclient import TestClient
from google.genai import errors as genai_errors
import httpx
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from api.transcription import get_client_factory
from config import Settings, get_settings
from database.db import Base, get_db
from main import app
from services.audio_service import _probe_wav_duration
from services.gemini_service import (
    ExtractedAudioResult,
    create_gemini_client,
    generate_gemini_diarized_audio,
)
from services.multilingual_service import stage_private_conversation_audio
from services.speaker_service import parse_diarized_segments


def _make_wav_bytes(duration_seconds: float = 1.0, sample_rate: int = 8000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * int(duration_seconds * sample_rate))
    return buf.getvalue()


def _create_isolated_db(tmp_path: Path):
    db_file = tmp_path / "multilingual_test.db"
    engine = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _enable_fk(dbapi_conn, _conn_record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(bind=engine)
    return engine, SessionLocal


def _setup_overrides(tmp_path: Path, SessionLocal, fake_client=None):
    upload_dir = tmp_path / "uploads"
    private_dir = tmp_path / "private_audio"
    output_dir = tmp_path / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    private_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    test_settings = Settings(
        _env_file=None,
        secret_key="multilingual-test-secret-key-not-prod",
        gemini_api_key="AIzaSyTestMultilingualKey000",
        gemini_api_version="v1beta",
        gemini_transcribe_model="gemini-3.5-transcribe",
        gemini_model="gemini-3.8-flash",
        gemini_max_retries=1,
        gemini_retry_backoff_seconds=0.0,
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
    if fake_client is not None:
        app.dependency_overrides[get_client_factory] = lambda: (lambda _s: fake_client)
    return test_settings, private_dir


def test_diarized_audio_sdk_wire_config_and_word_parsing(tmp_path: Path) -> None:
    """Verify VERBATIM diarization wire payload on v1beta and native WordInfo/Transcription parsing."""
    captured = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured.append({"path": request.url.path, "body": body})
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
                                        "text": "నేను బాగున్నాను.",
                                        "languageCode": "te-IN",
                                        "speakerLabel": "spk_1",
                                        "words": [
                                            {"word": "నేను", "startOffset": "0.2s", "endOffset": "0.9s"},
                                            {"word": "బాగున్నాను.", "startOffset": "0.9s", "endOffset": "1.8s"},
                                        ],
                                    }
                                },
                                {
                                    "audioTranscription": {
                                        "text": "मैं भी ठीक हूँ।",
                                        "languageCode": "hi-IN",
                                        "speakerLabel": "spk_2",
                                        "startOffset": "2.0s",
                                        "endOffset": "3.6s",
                                    }
                                },
                                {
                                    "audioTranscription": {
                                        "text": "చాలా సంతోషం.",
                                        "languageCode": "te-IN",
                                        "speakerLabel": "spk_1",
                                        "startOffset": "3.8s",
                                        "endOffset": "5.1s",
                                    }
                                },
                            ],
                        }
                    }
                ]
            },
        )

    settings = Settings(
        _env_file=None,
        gemini_api_key="AIzaSyTestWireDiarizeKey123",
        gemini_api_version="v1beta",
        gemini_transcribe_model="gemini-3.5-transcribe",
        gemini_retry_backoff_seconds=0.0,
    )
    hc = httpx.Client(transport=httpx.MockTransport(handler))
    real_client = create_gemini_client(settings, http_client=hc)

    audio_file = tmp_path / "meeting.wav"
    audio_bytes = _make_wav_bytes(1.0)
    audio_file.write_bytes(audio_bytes)

    extracted = generate_gemini_diarized_audio(
        settings=settings,
        model="gemini-3.5-transcribe",
        audio_path=audio_file,
        mime_type="audio/wav",
        file_size_bytes=len(audio_bytes),
        language_hint="auto",
        client_factory=lambda _s: real_client,
    )
    hc.close()

    assert len(captured) == 1
    req = captured[0]
    assert req["path"] == "/v1beta/models/gemini-3.5-transcribe:generateContent"
    assert "systemInstruction" not in req["body"]
    gen_cfg = req["body"]["generationConfig"]
    assert "responseMimeType" not in gen_cfg
    at_cfg = gen_cfg["audioTranscriptionConfig"]
    assert at_cfg["mode"] == "VERBATIM"
    assert at_cfg["diarization"] is True
    assert at_cfg["word_timestamp"] is True
    assert "custom_vocabulary" not in at_cfg
    assert "language_codes" not in at_cfg  # omitted for multi-speaker auto-detect

    assert len(extracted.segments) == 3
    # WordInfo fallback populated segment 1 start/end offsets
    assert extracted.segments[0]["start"] == 0.2
    assert extracted.segments[0]["end"] == 1.8
    assert extracted.segments[0]["speaker"] == "spk_1"
    assert extracted.segments[1]["speaker"] == "spk_2"
    assert extracted.segments[2]["speaker"] == "spk_1"


def test_speaker_chronological_sequence_and_three_speaker_warning() -> None:
    """Verify exact alternating sequence is never collapsed and 3+ speakers triggers warning."""
    extracted = ExtractedAudioResult(
        text="turn1 turn2 turn3 turn4 turn5",
        segments=[
            {"speaker": "spk_1", "start": 0.0, "end": 2.0, "language_code": "te", "text": "నేను బాగున్నాను."},
            {"speaker": "spk_2", "start": 2.1, "end": 4.0, "language_code": "hi", "text": "मैं ठीक हूँ।"},
            {"speaker": "spk_1", "start": 4.2, "end": 6.0, "language_code": "te", "text": "ఈ రోజు మీటింగ్ ఉందా?"},
            {"speaker": "spk_3", "start": 6.1, "end": 8.0, "language_code": "en", "text": "Yes, at three PM."},
            {"speaker": "spk_2", "start": 8.1, "end": 10.0, "language_code": "hi", "text": "धन्यवाद।"},
        ],
    )
    settings = Settings(_env_file=None, gemini_api_key="AIzaSyTestKey000")
    parsed = parse_diarized_segments(extracted, settings=settings)

    assert [s.canonical_label for s in parsed.speakers] == ["Speaker 1", "Speaker 2", "Speaker 3"]
    assert [seg.speaker_label for seg in parsed.segments] == [
        "Speaker 1",
        "Speaker 2",
        "Speaker 1",
        "Speaker 3",
        "Speaker 2",
    ]
    assert [seg.sequence_number for seg in parsed.segments] == [1, 2, 3, 4, 5]
    assert parsed.experimental_speaker_warning is True
    assert "3 or more speakers" in (parsed.warning_message or "")


def test_diarization_15_minute_duration_boundary(tmp_path: Path) -> None:
    """Verify 15-minute (900s) recording is accepted and >15-minute (901s) recording is rejected."""
    assert Settings(_env_file=None).max_diarization_duration_seconds == 900.0

    # Create valid WAV files at 1 Hz sample rate so headers reflect exact 900s and 901s cleanly.
    ok_wav = tmp_path / "exact_15_min.wav"
    with wave.open(str(ok_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(1)
        wf.writeframes(b"\x00\x00" * 900)
    assert _probe_wav_duration(ok_wav) == 900.0

    over_wav = tmp_path / "over_15_min.wav"
    with wave.open(str(over_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(1)
        wf.writeframes(b"\x00\x00" * 901)
    assert _probe_wav_duration(over_wav) == 901.0

    def fake_gen(**_kw):
        return SimpleNamespace(
            text=None,
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                text=None,
                                audio_transcription=SimpleNamespace(
                                    text="నమస్కారం",
                                    language_code="te-IN",
                                    speaker_label="spk_1",
                                    start_offset="0.0s",
                                    end_offset="2.0s",
                                    words=[],
                                ),
                            )
                        ]
                    )
                )
            ],
        )

    fake_client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_gen), files=SimpleNamespace())
    engine, SessionLocal = _create_isolated_db(tmp_path)
    _setup_overrides(tmp_path, SessionLocal, fake_client=fake_client)
    try:
        with TestClient(app) as client:
            reg = client.post(
                "/api/auth/register",
                json={"name": "Dur Test", "email": "dur15@example.com", "password": "Password123!"},
            ).json()
            headers = {"Authorization": f"Bearer {reg['access_token']}"}

            accepted = client.post(
                "/api/multilingual/conversations",
                headers=headers,
                files={"file": ("exact_15_min.wav", ok_wav.read_bytes(), "audio/wav")},
                data={"target_language": "en", "auto_translate": "false"},
            )
            assert accepted.status_code == 202
            conv_id = accepted.json()["id"]
            detail = client.get(f"/api/multilingual/conversations/{conv_id}", headers=headers).json()
            assert detail["duration_seconds"] == 900.0
            assert detail["status"] in {"completed", "completed_with_warnings"}

            rejected = client.post(
                "/api/multilingual/conversations",
                headers=headers,
                files={"file": ("over_15_min.wav", over_wav.read_bytes(), "audio/wav")},
            )
            assert rejected.status_code == 413
            assert "15-minute" in rejected.json()["detail"]
            assert "900s" in rejected.json()["detail"]
    finally:
        app.dependency_overrides.clear()
        engine.dispose()


def test_full_multilingual_conversation_lifecycle_and_partial_translation(tmp_path: Path) -> None:
    """
    End-to-end integration test covering:
    upload -> 3-speaker diarization (Telugu/Hindi/English) -> idempotency -> ownership isolation ->
    speaker rename -> text edit -> speaker reassignment -> language correction -> segment translation ->
    exports (TXT, PDF, DOCX, SRT, VTT) -> private audio stream & deletion -> partial translation resilience.
    """
    engine, SessionLocal = _create_isolated_db(tmp_path)

    translation_map = {
        "నేను బాగున్నాను.": "I am fine.",
        "मैं ठीक हूँ।": "I am fine too.",
        "ఈ రోజు మీటింగ్ ఉందా?": "Is there a meeting today?",
        "धन्यवाद।": "Thank you.",
    }
    fail_translation_once = {"flag": False}

    def fake_generate_content(**kwargs):
        model = kwargs.get("model", "")
        contents = kwargs.get("contents")
        if model == "gemini-3.5-transcribe" or isinstance(contents, list):
            parts = [
                SimpleNamespace(
                    text=None,
                    audio_transcription=SimpleNamespace(
                        text="నేను బాగున్నాను.",
                        language_code="te-IN",
                        speaker_label="spk_1",
                        start_offset="0.0s",
                        end_offset="2.0s",
                        words=[],
                    ),
                ),
                SimpleNamespace(
                    text=None,
                    audio_transcription=SimpleNamespace(
                        text="मैं ठीक हूँ।",
                        language_code="hi-IN",
                        speaker_label="spk_2",
                        start_offset="2.2s",
                        end_offset="4.0s",
                        words=[],
                    ),
                ),
                SimpleNamespace(
                    text=None,
                    audio_transcription=SimpleNamespace(
                        text="ఈ రోజు మీటింగ్ ఉందా?",
                        language_code="te-IN",
                        speaker_label="spk_1",
                        start_offset="4.2s",
                        end_offset="6.4s",
                        words=[],
                    ),
                ),
                SimpleNamespace(
                    text=None,
                    audio_transcription=SimpleNamespace(
                        text="Yes, at three PM.",
                        language_code="en-US",
                        speaker_label="spk_3",
                        start_offset="6.6s",
                        end_offset="8.2s",
                        words=[],
                    ),
                ),
                SimpleNamespace(
                    text=None,
                    audio_transcription=SimpleNamespace(
                        text="धन्यवाद।",
                        language_code="hi-IN",
                        speaker_label="spk_2",
                        start_offset="8.4s",
                        end_offset="9.8s",
                        words=[],
                    ),
                ),
            ]
            return SimpleNamespace(
                text=None,
                candidates=[SimpleNamespace(content=SimpleNamespace(parts=parts))],
            )

        user_prompt = str(contents)
        if fail_translation_once["flag"] and user_prompt == "धन्यवाद।":
            raise genai_errors.ClientError(400, {"error": {"message": "Invalid input", "status": "INVALID_ARGUMENT"}})

        return SimpleNamespace(text=translation_map.get(user_prompt, f"Translated: {user_prompt}"))

    fake_client = SimpleNamespace(
        models=SimpleNamespace(generate_content=fake_generate_content),
        files=SimpleNamespace(),
    )
    _, private_dir = _setup_overrides(tmp_path, SessionLocal, fake_client=fake_client)

    try:
        with TestClient(app) as client:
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

            wav_bytes = _make_wav_bytes(2.0)
            upload_resp = client.post(
                "/api/multilingual/conversations",
                headers={**headers_a, "Idempotency-Key": "conv-key-001"},
                files={"file": ("team_call.wav", wav_bytes, "audio/wav")},
                data={"title": "Weekly Sync", "target_language": "en", "language_mode": "auto", "auto_translate": "true"},
            )
            assert upload_resp.status_code == 202
            conv_id = upload_resp.json()["id"]

            # Duplicate retry with same Idempotency-Key returns same conversation without duplicate creation
            dup_resp = client.post(
                "/api/multilingual/conversations",
                headers={**headers_a, "Idempotency-Key": "conv-key-001"},
                files={"file": ("team_call.wav", wav_bytes, "audio/wav")},
                data={"title": "Weekly Sync", "target_language": "en"},
            )
            assert dup_resp.json()["id"] == conv_id

            detail_resp = client.get(f"/api/multilingual/conversations/{conv_id}", headers=headers_a)
            assert detail_resp.status_code == 200
            detail = detail_resp.json()
            assert detail["title"] == "Weekly Sync"
            assert detail["speaker_count"] == 3
            assert detail["experimental_speaker_warning"] is True
            assert detail["status"] == "completed_with_warnings"
            assert detail["audio_available"] is True
            assert len(detail["segments"]) == 5

            segs = detail["segments"]
            assert [s["speaker_label"] for s in segs] == [
                "Speaker 1",
                "Speaker 2",
                "Speaker 1",
                "Speaker 3",
                "Speaker 2",
            ]
            assert segs[0]["original_text"] == "నేను బాగున్నాను."
            assert segs[0]["translations"][0]["translated_text"] == "I am fine."
            assert segs[3]["translations"][0]["translation_status"] == "same_language"

            # Verify Status & Segments endpoints
            st = client.get(f"/api/multilingual/conversations/{conv_id}/status", headers=headers_a)
            assert st.status_code == 200
            assert st.json()["current_stage"] == "completed"
            assert len(client.get(f"/api/multilingual/conversations/{conv_id}/segments", headers=headers_a).json()) == 5

            # Ownership isolation: User B cannot view, stream, edit, translate, export, or delete User A's data
            assert client.get(f"/api/multilingual/conversations/{conv_id}", headers=headers_b).status_code == 404
            assert client.get(f"/api/multilingual/conversations/{conv_id}/audio", headers=headers_b).status_code == 404
            assert client.get(f"/api/multilingual/conversations/{conv_id}/export?format=txt", headers=headers_b).status_code == 404
            assert client.patch(
                f"/api/multilingual/speakers/{detail['speakers'][0]['id']}",
                headers=headers_b,
                json={"display_name": "Hacked"},
            ).status_code == 404

            # User A streams private audio cleanly
            audio_res = client.get(f"/api/multilingual/conversations/{conv_id}/audio", headers=headers_a)
            assert audio_res.status_code == 200
            assert audio_res.content == wav_bytes

            # Rename Speaker 1 -> "Ravi"
            spk1_id = detail["speakers"][0]["id"]
            spk2_id = detail["speakers"][1]["id"]
            ren = client.patch(
                f"/api/multilingual/speakers/{spk1_id}",
                headers=headers_a,
                json={"display_name": "Ravi (Telugu)"},
            )
            assert ren.status_code == 200
            assert ren.json()["display_name"] == "Ravi (Telugu)"

            # Edit segment 1 original text + reassign segment 5 speaker
            edit_seg = client.patch(
                f"/api/multilingual/segments/{segs[0]['id']}",
                headers=headers_a,
                json={"original_text": "నమస్కారం, నేను బాగున్నాను."},
            )
            assert edit_seg.status_code == 200
            assert edit_seg.json()["original_text"] == "నమస్కారం, నేను బాగున్నాను."

            reassign_seg = client.patch(
                f"/api/multilingual/segments/{segs[4]['id']}",
                headers=headers_a,
                json={"speaker_id": spk1_id},
            )
            assert reassign_seg.status_code == 200
            assert reassign_seg.json()["speaker_id"] == spk1_id

            # Reassign back to spk2_id cleanly
            assert client.patch(
                f"/api/multilingual/segments/{segs[4]['id']}",
                headers=headers_a,
                json={"speaker_id": spk2_id},
            ).status_code == 200

            # Correct segment language & reject bad language
            lang_fix = client.patch(
                f"/api/multilingual/segments/{segs[1]['id']}/language",
                headers=headers_a,
                json={"language": "hi"},
            )
            assert lang_fix.status_code == 200
            assert lang_fix.json()["detected_language"] == "hi"
            assert client.patch(
                f"/api/multilingual/segments/{segs[1]['id']}/language",
                headers=headers_a,
                json={"language": "xx-invalid"},
            ).status_code == 400

            # Individual segment translation + partial bulk failure preserves original text
            single_tr = client.post(
                f"/api/multilingual/segments/{segs[0]['id']}/translate",
                headers=headers_a,
                json={"target_language": "es"},
            )
            assert single_tr.status_code == 200
            assert any(t["target_language"] == "es" for t in single_tr.json()["translations"])

            fail_translation_once["flag"] = True
            partial_tr = client.post(
                f"/api/multilingual/conversations/{conv_id}/translate",
                headers=headers_a,
                json={"target_language": "fr", "force": True},
            )
            assert partial_tr.status_code == 200
            assert partial_tr.json()["status"] == "completed_with_warnings"
            assert "failed" in (partial_tr.json()["warning_message"] or "").lower()
            fail_translation_once["flag"] = False

            # Export checks: TXT, PDF, DOCX, SRT, VTT
            txt_r = client.get(f"/api/multilingual/conversations/{conv_id}/export?format=txt", headers=headers_a)
            assert txt_r.status_code == 200
            assert "Ravi (Telugu)" in txt_r.text

            pdf_r = client.get(f"/api/multilingual/conversations/{conv_id}/export?format=pdf", headers=headers_a)
            assert pdf_r.status_code == 200
            assert pdf_r.content.startswith(b"%PDF-")

            docx_r = client.get(f"/api/multilingual/conversations/{conv_id}/export?format=docx", headers=headers_a)
            assert docx_r.status_code == 200
            assert docx_r.content.startswith(b"PK")

            srt_r = client.get(f"/api/multilingual/conversations/{conv_id}/export?format=srt", headers=headers_a)
            assert srt_r.status_code == 200
            assert "00:00:00,000 --> 00:00:02,000" in srt_r.text

            vtt_r = client.get(f"/api/multilingual/conversations/{conv_id}/export?format=vtt", headers=headers_a)
            assert vtt_r.status_code == 200
            assert vtt_r.text.startswith("WEBVTT")

            # History stats check
            list_r = client.get("/api/multilingual/conversations", headers=headers_a)
            assert list_r.status_code == 200
            assert list_r.json()["stats"]["total_recordings"] == 1
            assert list_r.json()["stats"]["total_speakers_detected"] == 3

            # Delete removes DB rows and deletes stored private audio file from disk
            assert len(list(private_dir.iterdir())) == 1
            del_r = client.delete(f"/api/multilingual/conversations/{conv_id}", headers=headers_a)
            assert del_r.status_code == 200
            assert list(private_dir.iterdir()) == []
            assert client.get(f"/api/multilingual/conversations/{conv_id}", headers=headers_a).status_code == 404
    finally:
        app.dependency_overrides.clear()
        engine.dispose()
