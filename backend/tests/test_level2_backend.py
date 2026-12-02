"""Level 2 backend verification tests: config, health, routing, validation, and CORS."""

from fastapi.testclient import TestClient

from config import Settings
from main import app


def test_root_endpoint() -> None:
    """Verify root endpoint returns service metadata."""
    with TestClient(app) as client:
        response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["service"] == "VoiceText AI"
    assert data["status"] == "running"
    assert data["health"] == "/api/health"


def test_health_endpoint_and_no_secret_leakage() -> None:
    """Verify /api/health returns readiness flags without exposing secrets."""
    with TestClient(app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["online_only"] is True
    assert data["storage_ready"] is True
    assert isinstance(data["gemini_configured"], bool)
    assert "secret_key" not in data
    assert "gemini_api_key" not in data


def test_languages_endpoint_and_search_filter() -> None:
    """Verify /api/languages lists required languages and supports filtering."""
    with TestClient(app) as client:
        response = client.get("/api/languages")
        assert response.status_code == 200
        data = response.json()
        codes = {item["code"] for item in data["languages"]}
        for required in ("en", "te", "hi", "ta", "kn", "ml", "bn", "mr"):
            assert required in codes

        filtered = client.get("/api/languages?search=telugu")
        assert filtered.status_code == 200
        filtered_data = filtered.json()
        assert filtered_data["total"] == 1
        assert filtered_data["languages"][0]["code"] == "te"


def test_required_openapi_routes_registered() -> None:
    """Verify all required Level 2 API routes appear in the OpenAPI schema."""
    with TestClient(app) as client:
        response = client.get("/openapi.json")
    assert response.status_code == 200
    paths = response.json()["paths"]

    expected = {
        "/api/auth/register": ["post"],
        "/api/auth/login": ["post"],
        "/api/auth/logout": ["post"],
        "/api/auth/me": ["get"],
        "/api/transcribe": ["post"],
        "/api/transcribe/live": ["post"],
        "/api/transcriptions": ["get"],
        "/api/transcriptions/{transcription_id}": ["get", "delete"],
        "/api/languages": ["get"],
        "/api/translate": ["post"],
        "/api/dashboard/stats": ["get"],
        "/api/health": ["get"],
    }
    for path, methods in expected.items():
        assert path in paths, f"Missing route {path}"
        for method in methods:
            assert method in paths[path], f"Missing method {method} on {path}"


def test_validation_and_http_error_format() -> None:
    """Verify centralized exception handlers return standardized JSON errors."""
    with TestClient(app) as client:
        invalid_resp = client.post(
            "/api/auth/register",
            json={"name": "A", "email": "not-an-email", "password": "123"},
        )
        assert invalid_resp.status_code == 422
        err = invalid_resp.json()
        assert err["status_code"] == 422
        assert err["error_code"] == "VALIDATION_ERROR"
        assert "timestamp" in err

        not_found_resp = client.get("/api/does-not-exist")
        assert not_found_resp.status_code == 404
        nf_err = not_found_resp.json()
        assert nf_err["status_code"] == 404
        assert nf_err["error_code"] == "HTTP_404"

        unauth_resp = client.get("/api/dashboard/stats")
        assert unauth_resp.status_code == 401
        unauth_err = unauth_resp.json()
        assert unauth_err["error_code"] == "HTTP_401"

        unconfig_resp = client.post(
            "/api/translate",
            json={"text": "Hello", "source_language": "en", "target_language": "te"},
        )
        assert unconfig_resp.status_code == 503
        unconfig_err = unconfig_resp.json()
        assert unconfig_err["error_code"] == "HTTP_503"


def test_cors_headers_for_allowed_origin() -> None:
    """Verify CORS allows configured frontend origin."""
    with TestClient(app) as client:
        response = client.options(
            "/api/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_settings_helpers(monkeypatch) -> None:
    """Verify Settings derived helpers parse extensions, sizes, env vars, and API version defaults."""
    s = Settings(
        _env_file=None,
        gemini_api_key="your-gemini-api-key-here",
        max_upload_size_mb=10,
        allowed_audio_extensions="MP3, wav , .m4a",
        cors_origins="http://localhost:5173/, https://voicetext.example.com/",
    )
    assert s.gemini_configured is False
    assert s.gemini_api_version == "v1beta"
    assert s.effective_api_version == "v1beta"
    assert s.effective_transcribe_model == "gemini-3.5-transcribe"
    assert s.effective_text_model == "gemini-3.8-flash"
    assert s.max_upload_size_bytes == 10 * 1024 * 1024
    assert s.allowed_extensions_set == {"mp3", "wav", "m4a"}
    assert s.cors_origins_list == ["http://localhost:5173", "https://voicetext.example.com"]

    monkeypatch.setenv("GEMINI_API_VERSION", "v1beta")
    monkeypatch.setenv("GEMINI_API_KEY", "AIzaSyTestExampleKeyValue")
    configured = Settings(_env_file=None)
    assert configured.gemini_configured is True
    assert configured.gemini_api_version == "v1beta"
    assert configured.effective_api_version == "v1beta"
