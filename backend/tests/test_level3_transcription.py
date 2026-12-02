"""Level 3 tests for audio validation, cleanup, and online Google Gemini transcription."""

import io
import json
from pathlib import Path
from types import SimpleNamespace
import wave

from fastapi.testclient import TestClient
from google.genai import errors as genai_errors
import httpx

from api.transcription import get_client_factory
from config import Settings, get_settings
from main import app
from services.gemini_service import (
    GEMINI_API_VERSION,
    create_gemini_client,
    generate_gemini_audio_json,
    generate_gemini_json,
    generate_gemini_text,
)


def _make_wav_bytes(duration_seconds: float = 0.5, sample_rate: int = 8000) -> bytes:
    """Generate a valid silent PCM WAV payload in memory for upload tests."""
    buf = io.BytesIO()
    num_frames = int(duration_seconds * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * num_frames)
    return buf.getvalue()


class _FakeGeminiModels:
    """Captures Gemini models.generate_content calls and returns SDK-shaped payloads."""

    def __init__(self, handler):
        self.calls = []
        self._handler = handler

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return self._handler(kwargs)


class _FakeGeminiFiles:
    """Tracks Gemini Files API upload/delete calls."""

    def __init__(self):
        self.uploaded = []
        self.deleted = []

    def upload(self, **kwargs):
        self.uploaded.append(kwargs)
        return SimpleNamespace(name="files/temp-audio-123")

    def delete(self, **kwargs):
        self.deleted.append(kwargs)
        return SimpleNamespace()


class _FakeGeminiClient:
    """Drop-in test double for google.genai.Client."""

    def __init__(self, handler):
        self.models = _FakeGeminiModels(handler)
        self.files = _FakeGeminiFiles()


def _setup_test_overrides(
    tmp_path: Path,
    fake_client=None,
    gemini_key: str = "AIzaSyTestValidGeminiKey",
    max_mb: int = 25,
):
    """Override FastAPI settings and client factory cleanly per test."""
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    test_settings = Settings(
        gemini_api_key=gemini_key,
        max_upload_size_mb=max_mb,
        temp_upload_dir=str(upload_dir),
        output_dir=str(output_dir),
    )
    app.dependency_overrides[get_settings] = lambda: test_settings
    if fake_client is not None:
        app.dependency_overrides[get_client_factory] = lambda: (lambda _s: fake_client)
    return test_settings, upload_dir


def _clear_overrides() -> None:
    app.dependency_overrides.clear()


def test_transcribe_requires_configured_gemini_key(tmp_path: Path) -> None:
    """Must return 503 (never fake transcripts) and delete temp upload when unconfigured."""
    _, upload_dir = _setup_test_overrides(tmp_path, gemini_key="your-gemini-api-key-here")
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/api/transcribe",
                files={"file": ("sample.wav", _make_wav_bytes(), "audio/wav")},
            )
        assert resp.status_code == 503
        assert "GEMINI_API_KEY" in resp.json()["detail"]
        assert list(upload_dir.iterdir()) == []
    finally:
        _clear_overrides()


def test_upload_validation_and_size_limits(tmp_path: Path) -> None:
    """Verify extension, empty file, size limit, and offline/unsupported model rejection."""
    fake_client = _FakeGeminiClient(
        lambda _kw: SimpleNamespace(text=json.dumps({"transcript_text": "ok"}))
    )
    _, upload_dir = _setup_test_overrides(tmp_path, fake_client=fake_client, max_mb=1)
    try:
        with TestClient(app) as client:
            bad_ext = client.post(
                "/api/transcribe",
                files={"file": ("notes.txt", b"hello", "text/plain")},
            )
            assert bad_ext.status_code == 415

            empty_file = client.post(
                "/api/transcribe",
                files={"file": ("empty.wav", b"", "audio/wav")},
            )
            assert empty_file.status_code == 400

            oversized = client.post(
                "/api/transcribe",
                files={"file": ("huge.mp3", b"a" * (1024 * 1024 + 10), "audio/mpeg")},
            )
            assert oversized.status_code == 413

            offline_model = client.post(
                "/api/transcribe",
                files={"file": ("clip.wav", _make_wav_bytes(), "audio/wav")},
                data={"model": "faster-whisper"},
            )
            assert offline_model.status_code == 400

        assert list(upload_dir.iterdir()) == []
    finally:
        _clear_overrides()


def test_transcribe_english_auto_detect_and_path_sanitization(tmp_path: Path) -> None:
    """Verify English auto-detection with gemini-3.5-transcribe and safe filename sanitization."""
    payload = {
        "transcript_text": "Welcome to VoiceText AI speech recognition.",
        "detected_language_code": "en",
        "confidence": 0.96,
        "segments": [{"start": 0.0, "end": 0.5, "speaker": "A", "text": "Welcome to VoiceText AI speech recognition."}],
    }
    fake_client = _FakeGeminiClient(
        lambda _kw: SimpleNamespace(
            text=json.dumps(payload),
            usage_metadata=SimpleNamespace(model_dump=lambda exclude_none=True: {"total_token_count": 42}),
        )
    )
    _, upload_dir = _setup_test_overrides(tmp_path, fake_client=fake_client)
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/api/transcribe",
                files={"file": ("../../traversal/english_demo.wav", _make_wav_bytes(0.5), "audio/wav")},
                data={"language": "auto"},
            )
        assert resp.status_code == 200
        body = resp.json()
        assert body["filename"] == "english_demo.wav"
        assert body["transcript_text"] == "Welcome to VoiceText AI speech recognition."
        assert body["detected_language"] == "en"
        assert body["detected_language_name"] == "English"
        assert body["language_source"] == "auto-detected"
        assert body["selected_model"] == "gemini-3.5-transcribe"
        assert body["confidence"] == 0.96
        assert body["audio_duration_seconds"] == 0.5
        assert body["transcription_mode"] == "online_batch"
        assert body["segments"][0]["speaker"] == "A"
        assert list(upload_dir.iterdir()) == []
    finally:
        _clear_overrides()


def test_transcribe_telugu_and_hindi_multilingual(tmp_path: Path) -> None:
    """Verify Telugu (te) and Hindi (hi) transcription and script preservation."""
    def handler(kwargs):
        prompt = kwargs["contents"][0]
        if "(te)" in prompt:
            data = {
                "transcript_text": "నమస్కారం, ఇది వాయిస్ టెక్స్ట్ ఏఐ పరీక్ష.",
                "detected_language_code": "te",
                "segments": [],
            }
        else:
            data = {
                "transcript_text": "नमस्ते, यह वॉयस टेक्स्ट एआई का परीक्षण है।",
                "detected_language_code": "hi",
                "segments": [],
            }
        return SimpleNamespace(text=json.dumps(data))

    fake_client = _FakeGeminiClient(handler)
    _, upload_dir = _setup_test_overrides(tmp_path, fake_client=fake_client)
    try:
        with TestClient(app) as client:
            te_resp = client.post(
                "/api/transcribe",
                files={"file": ("telugu_sample.wav", _make_wav_bytes(), "audio/wav")},
                data={"language": "te"},
            )
            hi_resp = client.post(
                "/api/transcribe",
                files={"file": ("hindi_sample.wav", _make_wav_bytes(), "audio/wav")},
                data={"language": "Hindi"},
            )

        assert te_resp.status_code == 200
        te_data = te_resp.json()
        assert te_data["detected_language"] == "te"
        assert te_data["detected_language_name"] == "Telugu"
        assert te_data["language_source"] == "user-selected"
        assert "నమస్కారం" in te_data["transcript_text"]

        assert hi_resp.status_code == 200
        hi_data = hi_resp.json()
        assert hi_data["detected_language"] == "hi"
        assert hi_data["detected_language_name"] == "Hindi"
        assert hi_data["language_source"] == "user-selected"
        assert "नमस्ते" in hi_data["transcript_text"]
        assert list(upload_dir.iterdir()) == []
    finally:
        _clear_overrides()


def test_gemini_models_and_live_webm(tmp_path: Path) -> None:
    """Verify gemini-3.5-transcribe, gemini-3.8-flash, live .webm upload, and rejection of unverified models."""
    def handler(_kwargs):
        return SimpleNamespace(
            text=json.dumps(
                {
                    "transcript_text": "Speaker one speaking.",
                    "detected_language_code": "en",
                    "duration_seconds": 1.5,
                    "segments": [{"start": 0.0, "end": 1.5, "speaker": "A", "text": "Speaker one speaking."}],
                }
            )
        )

    fake_client = _FakeGeminiClient(handler)
    _, upload_dir = _setup_test_overrides(tmp_path, fake_client=fake_client)
    try:
        with TestClient(app) as client:
            r_live = client.post(
                "/api/transcribe/live",
                files={"file": ("mic.webm", b"webm-audio-bytes", "audio/webm")},
                data={"model": "gemini-3.5-transcribe"},
            )
            r_flash = client.post(
                "/api/transcribe",
                files={"file": ("meeting.mp3", b"mp3-audio-bytes", "audio/mpeg")},
                data={"model": "gemini-3.8-flash", "prompt": "Quarterly roadmap"},
            )
            r_invalid = client.post(
                "/api/transcribe",
                files={"file": ("meeting.mp3", b"mp3-audio-bytes", "audio/mpeg")},
                data={"model": "gemini-4-hydrogen"},
            )

        assert r_live.status_code == 200
        d_live = r_live.json()
        assert d_live["transcription_mode"] == "online_microphone_batch"
        assert d_live["selected_model"] == "gemini-3.5-transcribe"
        assert d_live["supports_diarization"] is True
        assert d_live["supports_timestamps"] is True

        assert r_flash.status_code == 200
        d_flash = r_flash.json()
        assert d_flash["selected_model"] == "gemini-3.8-flash"
        assert d_flash["segments"][0]["speaker"] == "A"

        assert r_invalid.status_code == 400
        assert "Unsupported transcription model" in r_invalid.json()["detail"]
        assert list(upload_dir.iterdir()) == []
    finally:
        _clear_overrides()


def test_gemini_error_mapping_and_cleanup(tmp_path: Path) -> None:
    """Verify upstream Gemini errors return safe status codes and clean up temp audio."""
    def raise_rate_limit(_kwargs):
        raise genai_errors.ClientError(429, {"error": {"message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}})

    fake_client = _FakeGeminiClient(raise_rate_limit)
    _, upload_dir = _setup_test_overrides(tmp_path, fake_client=fake_client)
    try:
        with TestClient(app) as client:
            r = client.post(
                "/api/transcribe",
                files={"file": ("clip.wav", _make_wav_bytes(), "audio/wav")},
            )
        assert r.status_code == 429
        assert list(upload_dir.iterdir()) == []
    finally:
        _clear_overrides()


def test_google_genai_sdk_wire_request_structure(tmp_path: Path) -> None:
    """Verify google-genai SDK serializes valid REST requests for gemini-3.5-transcribe and gemini-3.8-flash."""
    captured_requests = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append({"method": request.method, "path": request.url.path, "body": body})

        if "gemini-3.5-transcribe" in request.url.path:
            reply_text = json.dumps(
                {
                    "transcript_text": "Wire request verified.",
                    "detected_language_code": "en",
                    "duration_seconds": 0.5,
                    "segments": [{"start": 0.0, "end": 0.5, "speaker": "A", "text": "Wire request verified."}],
                }
            )
        elif body.get("generationConfig", {}).get("responseMimeType") == "application/json":
            reply_text = json.dumps({"summary": "Clean summary", "keywords": ["gemini"]})
        else:
            reply_text = "Namaste wire check."

        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "role": "model",
                            "parts": [{"text": reply_text}],
                        }
                    }
                ]
            },
        )

    settings = Settings(
        gemini_api_key="AIzaSyTestWireStructureKey000",
        gemini_transcribe_model="gemini-3.5-transcribe",
        gemini_model="gemini-3.8-flash",
    )

    default_client = create_gemini_client(settings)
    assert default_client._api_client._http_options.api_version == GEMINI_API_VERSION
    assert default_client._api_client._http_options.api_version == "v1beta"

    transport = httpx.MockTransport(mock_handler)
    sdk_httpx = httpx.Client(transport=transport)
    real_sdk_client = create_gemini_client(settings, http_client=sdk_httpx)

    audio_file = tmp_path / "wire_sample.wav"
    audio_bytes = _make_wav_bytes(0.5)
    audio_file.write_bytes(audio_bytes)

    parsed_audio, _ = generate_gemini_audio_json(
        settings=settings,
        model=settings.gemini_transcribe_model,
        audio_path=audio_file,
        mime_type="audio/wav",
        file_size_bytes=len(audio_bytes),
        system_instruction="Transcribe accurately.",
        prompt_text="Return JSON.",
        client_factory=lambda _s: real_sdk_client,
    )
    parsed_json = generate_gemini_json(
        settings=settings,
        model=settings.effective_text_model,
        system_instruction="Analyze text.",
        user_prompt="Summarize this.",
        client_factory=lambda _s: real_sdk_client,
    )
    translated_text = generate_gemini_text(
        settings=settings,
        model=settings.effective_text_model,
        system_instruction="Translate text.",
        user_prompt="Hello",
        client_factory=lambda _s: real_sdk_client,
    )

    sdk_httpx.close()

    assert parsed_audio["transcript_text"] == "Wire request verified."
    assert parsed_json == {"summary": "Clean summary", "keywords": ["gemini"]}
    assert translated_text == "Namaste wire check."

    assert len(captured_requests) == 3
    for req in captured_requests:
        assert req["path"].startswith("/v1beta/")
        assert not req["path"].startswith("/v1/")

    audio_req, json_req, text_req = captured_requests
    assert audio_req["method"] == "POST"
    assert audio_req["path"] == "/v1beta/models/gemini-3.5-transcribe:generateContent"
    audio_parts = audio_req["body"]["contents"][0]["parts"]
    assert any(
        "inlineData" in part
        and (part["inlineData"].get("mimeType") or part["inlineData"].get("mime_type")) == "audio/wav"
        for part in audio_parts
    )
    assert audio_req["body"]["generationConfig"]["responseMimeType"] == "application/json"

    assert json_req["method"] == "POST"
    assert json_req["path"] == "/v1beta/models/gemini-3.8-flash:generateContent"
    assert json_req["body"]["generationConfig"]["responseMimeType"] == "application/json"

    assert text_req["method"] == "POST"
    assert text_req["path"] == "/v1beta/models/gemini-3.8-flash:generateContent"
    assert "systemInstruction" in text_req["body"]
