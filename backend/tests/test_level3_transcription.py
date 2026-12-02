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
from services.audio_service import StagedAudioFile
from services.gemini_service import (
    DEFAULT_GEMINI_API_VERSION,
    INLINE_AUDIO_THRESHOLD_BYTES,
    create_gemini_client,
    generate_gemini_audio_transcription,
    generate_gemini_json,
    generate_gemini_text,
)
from services.transcription_service import transcribe_audio_file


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
    """Verify v1beta REST serialization, two-stage transcribe->flash flow, and 400 audio-only fallback."""
    captured_requests = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append({"method": request.method, "path": request.url.path, "body": body})

        if "gemini-3.5-transcribe" in request.url.path:
            # Verify developer/system instructions and JSON mode are NEVER sent to gemini-3.5-transcribe
            assert "systemInstruction" not in body
            gen_cfg = body.get("generationConfig", {})
            assert "responseMimeType" not in gen_cfg
            assert "responseSchema" not in gen_cfg
            reply_text = "Wire request verified cleanly."
        elif body.get("generationConfig", {}).get("responseMimeType") == "application/json":
            if "Summarize" in str(body):
                reply_text = json.dumps({"summary": "Clean summary", "keywords": ["gemini"]})
            else:
                reply_text = json.dumps({"detected_language_code": "en", "segments": []})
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
        gemini_api_version="v1beta",
        gemini_transcribe_model="gemini-3.5-transcribe",
        gemini_model="gemini-3.8-flash",
        gemini_retry_backoff_seconds=0.0,
    )

    default_client = create_gemini_client(settings)
    assert default_client._api_client._http_options.api_version == DEFAULT_GEMINI_API_VERSION
    assert default_client._api_client._http_options.api_version == "v1beta"

    transport = httpx.MockTransport(mock_handler)
    sdk_httpx = httpx.Client(transport=transport)
    real_sdk_client = create_gemini_client(settings, http_client=sdk_httpx)

    audio_file = tmp_path / "wire_sample.wav"
    audio_bytes = _make_wav_bytes(0.5)
    audio_file.write_bytes(audio_bytes)

    staged = StagedAudioFile(
        temp_path=audio_file,
        original_filename="wire_sample.wav",
        extension="wav",
        file_size_bytes=len(audio_bytes),
        duration_seconds=0.5,
    )
    tx_resp = transcribe_audio_file(
        staged_audio=staged,
        settings=settings,
        language="auto",
        model="gemini-3.5-transcribe",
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

    assert tx_resp.transcript_text == "Wire request verified cleanly."
    assert tx_resp.detected_language == "en"
    assert tx_resp.selected_model == "gemini-3.5-transcribe"
    assert parsed_json == {"summary": "Clean summary", "keywords": ["gemini"]}
    assert translated_text == "Namaste wire check."

    assert len(captured_requests) == 4
    for req in captured_requests:
        assert req["path"].startswith("/v1beta/")
        assert not req["path"].startswith("/v1/")

    audio_req, struct_req, json_req, text_req = captured_requests
    assert audio_req["method"] == "POST"
    assert audio_req["path"] == "/v1beta/models/gemini-3.5-transcribe:generateContent"
    assert "systemInstruction" not in audio_req["body"]
    audio_parts = audio_req["body"]["contents"][0]["parts"]
    assert any(
        "inlineData" in part
        and (part["inlineData"].get("mimeType") or part["inlineData"].get("mime_type")) == "audio/wav"
        for part in audio_parts
    )

    assert struct_req["path"] == "/v1beta/models/gemini-3.8-flash:generateContent"
    assert "systemInstruction" in struct_req["body"]
    assert struct_req["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert json_req["path"] == "/v1beta/models/gemini-3.8-flash:generateContent"
    assert text_req["path"] == "/v1beta/models/gemini-3.8-flash:generateContent"

    # Verify automatic 400 audio-only fallback if transcribe rejects auxiliary text part
    fallback_requests = []

    def fallback_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        fallback_requests.append(body)
        parts = body["contents"][0]["parts"]
        if any("text" in p for p in parts):
            return httpx.Response(
                400,
                json={"error": {"code": 400, "message": "Text parts not supported", "status": "INVALID_ARGUMENT"}},
            )
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"role": "model", "parts": [{"text": "Audio-only fallback ok."}]}}]},
        )

    fb_httpx = httpx.Client(transport=httpx.MockTransport(fallback_handler))
    fb_client = create_gemini_client(settings, http_client=fb_httpx)
    fb_result = generate_gemini_audio_transcription(
        settings=settings,
        model="gemini-3.5-transcribe",
        audio_path=audio_file,
        mime_type="audio/wav",
        file_size_bytes=len(audio_bytes),
        user_prompt="Transcribe verbatim.",
        client_factory=lambda _s: fb_client,
    )
    fb_httpx.close()
    sdk_httpx.close()

    assert fb_result.text == "Audio-only fallback ok."
    assert len(fallback_requests) == 2
    assert len(fallback_requests[1]["contents"][0]["parts"]) == 1
    assert "inlineData" in fallback_requests[1]["contents"][0]["parts"][0]


def test_error_classification_retries_special_parts_and_files_cleanup(tmp_path: Path) -> None:
    """Verify retry/no-retry rules, 404/400/429/422 handling, audio_transcription parts, and Files API cleanup."""
    settings = Settings(
        gemini_api_key="AIzaSyTestRetrySecretKey00",
        gemini_max_retries=2,
        gemini_retry_backoff_seconds=0.0,
    )
    audio_file = tmp_path / "sample.wav"
    audio_bytes = _make_wav_bytes(0.5)
    audio_file.write_bytes(audio_bytes)
    staged = StagedAudioFile(
        temp_path=audio_file,
        original_filename="sample.wav",
        extension="wav",
        file_size_bytes=len(audio_bytes),
        duration_seconds=0.5,
    )

    # 1. Permanent errors (400 / 403 / 404) must NOT retry
    for status_code, msg, err_status, expected_http in (
        (400, "Developer instruction is not enabled for this model", "INVALID_ARGUMENT", 400),
        (403, "API_KEY_INVALID", "PERMISSION_DENIED", 502),
        (404, "Model not found", "NOT_FOUND", 502),
    ):
        attempts = {"count": 0}

        def fail_perm(**_kw):
            attempts["count"] += 1
            raise genai_errors.ClientError(status_code, {"error": {"message": msg, "status": err_status}})

        perm_client = SimpleNamespace(models=SimpleNamespace(generate_content=fail_perm), files=_FakeGeminiFiles())
        try:
            generate_gemini_text(
                settings=settings,
                model="gemini-3.8-flash",
                system_instruction="test",
                user_prompt="hi",
                client_factory=lambda _s: perm_client,
            )
            assert False, "Expected HTTPException"
        except Exception as exc:
            assert getattr(exc, "status_code", None) == expected_http
            assert settings.gemini_api_key not in str(getattr(exc, "detail", ""))
        assert attempts["count"] == 1

    # 2. Retryable 503 succeeds on 2nd attempt
    retry_attempts = {"count": 0}

    def recover_after_503(**_kw):
        retry_attempts["count"] += 1
        if retry_attempts["count"] == 1:
            raise genai_errors.ServerError(503, {"error": {"message": "Overloaded", "status": "UNAVAILABLE"}})
        return SimpleNamespace(text="Recovered text")

    retry_client = SimpleNamespace(models=SimpleNamespace(generate_content=recover_after_503), files=_FakeGeminiFiles())
    recovered = generate_gemini_text(
        settings=settings,
        model="gemini-3.8-flash",
        system_instruction="test",
        user_prompt="hi",
        client_factory=lambda _s: retry_client,
    )
    assert recovered == "Recovered text"
    assert retry_attempts["count"] == 2

    # 3. Empty transcription raises HTTP 422
    empty_client = _FakeGeminiClient(lambda _kw: SimpleNamespace(text="   "))
    try:
        transcribe_audio_file(
            staged_audio=staged,
            settings=settings,
            language="en",
            client_factory=lambda _s: empty_client,
        )
        assert False, "Expected 422 on empty transcription"
    except Exception as exc:
        assert getattr(exc, "status_code", None) == 422

    # 4. Specialized part.audio_transcription parsing + large file upload cleanup
    audio_tx_part = SimpleNamespace(
        text=None,
        audio_transcription=SimpleNamespace(
            text="నేను బాగున్నాను",
            language_code="te-IN",
            speaker_label="spk_1",
            start_offset="0.5s",
            end_offset="2.0s",
        ),
    )
    files_tracker = _FakeGeminiFiles()
    files_tracker.get = lambda name: SimpleNamespace(name=name, state=SimpleNamespace(name="ACTIVE"))
    large_client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **_kw: SimpleNamespace(
                text=None,
                candidates=[SimpleNamespace(content=SimpleNamespace(parts=[audio_tx_part]))],
            )
        ),
        files=files_tracker,
    )
    large_staged = StagedAudioFile(
        temp_path=audio_file,
        original_filename="large_telugu.wav",
        extension="wav",
        file_size_bytes=INLINE_AUDIO_THRESHOLD_BYTES + 1024,
        duration_seconds=120.0,
    )
    large_res = transcribe_audio_file(
        staged_audio=large_staged,
        settings=settings,
        language="auto",
        client_factory=lambda _s: large_client,
    )
    assert large_res.transcript_text == "నేను బాగున్నాను"
    assert large_res.detected_language == "te"
    assert large_res.segments[0].speaker == "spk_1"
    assert large_res.segments[0].start == 0.5
    assert large_res.segments[0].end == 2.0
    assert len(files_tracker.uploaded) == 1
    assert len(files_tracker.deleted) == 1


def test_real_settings_v1beta_client_and_operations(tmp_path: Path, monkeypatch) -> None:
    """Instantiate real Settings/get_settings(), verify v1beta default/env loading, and test audio + text ops."""
    captured_paths = []

    def mock_handler(request: httpx.Request) -> httpx.Response:
        captured_paths.append((request.method, request.url.path))
        body = json.loads(request.content.decode("utf-8"))
        if "gemini-3.5-transcribe" in request.url.path:
            text = "Real settings audio transcription."
        elif body.get("generationConfig", {}).get("responseMimeType") == "application/json":
            text = json.dumps({"detected_language_code": "en", "segments": []})
        else:
            text = "Real settings text response."
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"role": "model", "parts": [{"text": text}]}}]},
        )

    get_settings.cache_clear()
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyTestRealSettingsEnvKey")
    monkeypatch.setenv("GEMINI_API_VERSION", "v1beta")
    monkeypatch.setenv("GEMINI_TRANSCRIBE_MODEL", "gemini-3.5-transcribe")
    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.8-flash")
    sdk_httpx = httpx.Client(transport=httpx.MockTransport(mock_handler))

    try:
        real_settings = get_settings()
        assert isinstance(real_settings, Settings)
        assert real_settings.gemini_api_version == "v1beta"
        assert real_settings.effective_api_version == "v1beta"

        # Calling production create_gemini_client directly must not raise AttributeError
        prod_client = create_gemini_client(real_settings)
        assert prod_client._api_client._http_options.api_version == "v1beta"

        wire_client = create_gemini_client(real_settings, http_client=sdk_httpx)
        audio_file = tmp_path / "real_settings.wav"
        audio_bytes = _make_wav_bytes(0.5)
        audio_file.write_bytes(audio_bytes)
        staged = StagedAudioFile(
            temp_path=audio_file,
            original_filename="real_settings.wav",
            extension="wav",
            file_size_bytes=len(audio_bytes),
            duration_seconds=0.5,
        )

        audio_res = transcribe_audio_file(
            staged_audio=staged,
            settings=real_settings,
            language="auto",
            client_factory=lambda _s: wire_client,
        )
        text_res = generate_gemini_text(
            settings=real_settings,
            model=real_settings.effective_text_model,
            system_instruction="Translate concisely.",
            user_prompt="Hello",
            client_factory=lambda _s: wire_client,
        )

        assert audio_res.transcript_text == "Real settings audio transcription."
        assert audio_res.detected_language == "en"
        assert text_res == "Real settings text response."
        assert captured_paths == [
            ("POST", "/v1beta/models/gemini-3.5-transcribe:generateContent"),
            ("POST", "/v1beta/models/gemini-3.8-flash:generateContent"),
            ("POST", "/v1beta/models/gemini-3.8-flash:generateContent"),
        ]
    finally:
        sdk_httpx.close()
        get_settings.cache_clear()
