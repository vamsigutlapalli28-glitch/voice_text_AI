"""Level 3 tests for audio validation, cleanup, and online OpenAI transcription engine."""

import io
import math
from pathlib import Path
from types import SimpleNamespace
import wave

from fastapi.testclient import TestClient
import httpx
import openai

from api.transcription import get_client_factory
from config import Settings, get_settings
from main import app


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


class _FakeTranscriptionsResource:
    """Captures OpenAI audio.transcriptions.create calls and returns SDK-shaped payloads."""

    def __init__(self, handler):
        self.calls = []
        self._handler = handler

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._handler(kwargs)


class _FakeOpenAIClient:
    """Drop-in test double for openai.OpenAI."""

    def __init__(self, handler):
        self.transcriptions = _FakeTranscriptionsResource(handler)
        self.audio = SimpleNamespace(transcriptions=self.transcriptions)


def _setup_test_overrides(tmp_path: Path, fake_client=None, openai_key: str = "sk-test-valid-key", max_mb: int = 25):
    """Override FastAPI settings and client factory cleanly per test."""
    upload_dir = tmp_path / "uploads"
    output_dir = tmp_path / "outputs"
    upload_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    test_settings = Settings(
        openai_api_key=openai_key,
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


def test_transcribe_requires_configured_openai_key(tmp_path: Path) -> None:
    """Must return 503 (never fake transcripts) and delete temp upload when unconfigured."""
    _, upload_dir = _setup_test_overrides(tmp_path, openai_key="your-openai-api-key-here")
    try:
        with TestClient(app) as client:
            resp = client.post(
                "/api/transcribe",
                files={"file": ("sample.wav", _make_wav_bytes(), "audio/wav")},
            )
        assert resp.status_code == 503
        assert "OPENAI_API_KEY" in resp.json()["detail"]
        assert list(upload_dir.iterdir()) == []
    finally:
        _clear_overrides()


def test_upload_validation_and_size_limits(tmp_path: Path) -> None:
    """Verify extension, empty file, size limit, and offline model rejection."""
    fake_client = _FakeOpenAIClient(lambda _kw: SimpleNamespace(text="ok", languages=[]))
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
    """Verify English auto-detection with gpt-transcribe and safe filename sanitization."""
    fake_client = _FakeOpenAIClient(
        lambda _kw: SimpleNamespace(
            text="Welcome to VoiceText AI speech recognition.",
            languages=[SimpleNamespace(code="en")],
            usage=SimpleNamespace(type="tokens", input_tokens=20, output_tokens=8, total_tokens=28, model_dump=lambda: {"type": "tokens", "total_tokens": 28}),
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
        assert body["selected_model"] == "gpt-transcribe"
        assert body["audio_duration_seconds"] == 0.5
        assert body["transcription_mode"] == "online_batch"
        assert "language" not in fake_client.transcriptions.calls[0]
        assert list(upload_dir.iterdir()) == []
    finally:
        _clear_overrides()


def test_transcribe_telugu_and_hindi_multilingual(tmp_path: Path) -> None:
    """Verify Telugu (te) and Hindi (hi) transcription and script preservation."""
    def handler(kwargs):
        lang = kwargs.get("language")
        if lang == "te":
            return SimpleNamespace(
                text="నమస్కారం, ఇది వాయిస్ టెక్స్ట్ ఏఐ పరీక్ష.",
                languages=[SimpleNamespace(code="te")],
            )
        return SimpleNamespace(
            text="नमस्ते, यह वॉयस टेक्स्ट एआई का परीक्षण है।",
            languages=[SimpleNamespace(code="hi")],
        )

    fake_client = _FakeOpenAIClient(handler)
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

        assert fake_client.transcriptions.calls[0]["language"] == "te"
        assert fake_client.transcriptions.calls[1]["language"] == "hi"
        assert list(upload_dir.iterdir()) == []
    finally:
        _clear_overrides()


def test_model_specific_formats_and_live_webm(tmp_path: Path) -> None:
    """Verify gpt-4o-transcribe logprobs, whisper-1 verbose_json, diarize params, and live webm."""
    def handler(kwargs):
        model = kwargs["model"]
        if model == "gpt-4o-transcribe":
            return SimpleNamespace(
                text="Confidence test",
                logprobs=[SimpleNamespace(logprob=math.log(0.9)), SimpleNamespace(logprob=math.log(0.8))],
            )
        if model == "whisper-1":
            return SimpleNamespace(
                text="Segment test",
                language="telugu",
                duration=2.34,
                segments=[SimpleNamespace(id=0, start=0.0, end=2.34, text="Segment test")],
            )
        return SimpleNamespace(
            text="Speaker one speaking.",
            segments=[SimpleNamespace(id="seg_0", start=0.0, end=1.5, text="Speaker one speaking.", speaker="speaker_0")],
        )

    fake_client = _FakeOpenAIClient(handler)
    _, upload_dir = _setup_test_overrides(tmp_path, fake_client=fake_client)
    try:
        with TestClient(app) as client:
            r_4o = client.post(
                "/api/transcribe/live",
                files={"file": ("mic.webm", b"webm-audio-bytes", "audio/webm")},
                data={"model": "gpt-4o-transcribe"},
            )
            r_whisper = client.post(
                "/api/transcribe",
                files={"file": ("speech.ogg", b"ogg-audio-bytes", "audio/ogg")},
                data={"model": "whisper-1"},
            )
            r_diarize = client.post(
                "/api/transcribe",
                files={"file": ("meeting.mp3", b"mp3-audio-bytes", "audio/mpeg")},
                data={"model": "gpt-4o-transcribe-diarize", "prompt": "Should be omitted"},
            )

        assert r_4o.status_code == 200
        d_4o = r_4o.json()
        assert d_4o["transcription_mode"] == "online_microphone_batch"
        assert d_4o["confidence"] == 0.85
        assert fake_client.transcriptions.calls[0]["include"] == ["logprobs"]

        assert r_whisper.status_code == 200
        d_whisper = r_whisper.json()
        assert d_whisper["detected_language"] == "te"
        assert d_whisper["detected_language_name"] == "Telugu"
        assert d_whisper["audio_duration_seconds"] == 2.34
        assert len(d_whisper["segments"]) == 1
        assert fake_client.transcriptions.calls[1]["response_format"] == "verbose_json"

        assert r_diarize.status_code == 200
        d_diarize = r_diarize.json()
        assert d_diarize["segments"][0]["speaker"] == "speaker_0"
        diarize_call = fake_client.transcriptions.calls[2]
        assert diarize_call["response_format"] == "diarized_json"
        assert diarize_call["chunking_strategy"] == "auto"
        assert "prompt" not in diarize_call
        assert list(upload_dir.iterdir()) == []
    finally:
        _clear_overrides()


def test_openai_error_mapping_and_cleanup(tmp_path: Path) -> None:
    """Verify upstream OpenAI errors return safe status codes and clean up temp audio."""
    req = httpx.Request("POST", "https://api.openai.com/v1/audio/transcriptions")
    resp = httpx.Response(429, request=req)

    def raise_rate_limit(_kwargs):
        raise openai.RateLimitError("rate limited", response=resp, body=None)

    fake_client = _FakeOpenAIClient(raise_rate_limit)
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
