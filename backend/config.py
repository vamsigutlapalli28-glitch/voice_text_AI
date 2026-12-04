"""Application configuration loaded from backend environment variables."""

from functools import lru_cache
from pathlib import Path
from typing import List, Set

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent


class Settings(BaseSettings):
    """Typed application settings for VoiceText AI backend."""

    # Application
    app_name: str = "VoiceText AI"
    app_version: str = "0.3.0"
    app_env: str = "development"
    debug: bool = True
    host: str = "0.0.0.0"
    port: int = 8000
    log_level: str = "INFO"

    # Security & Rate Limiting
    secret_key: str = "replace-with-a-strong-random-secret-key"
    voice_embedding_key: str = ""
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = Field(default=60, ge=5, le=10080)
    rate_limit_default: str = "60/minute"

    # SpeechBrain Speaker Verification (Doctor Voice ID)
    speechbrain_model_source: str = "speechbrain/spkrec-ecapa-voxceleb"
    speechbrain_savedir: str = "../pretrained_models/spkrec-ecapa-voxceleb"
    voice_enrollment_min_seconds: float = Field(default=10.0, ge=3.0, le=30.0)
    voice_enrollment_max_seconds: float = Field(default=15.0, ge=5.0, le=60.0)
    voice_match_threshold: float = Field(default=0.68, ge=0.2, le=0.99)
    voice_uncertain_threshold: float = Field(default=0.56, ge=0.1, le=0.95)
    voice_match_margin_threshold: float = Field(default=0.06, ge=0.0, le=0.5)
    voice_min_chunk_seconds: float = Field(default=1.5, ge=0.5, le=10.0)
    audio_cleanup_abandon_hours: int = Field(default=6, ge=1, le=168)

    # Database
    database_url: str = "postgresql+psycopg://postgres:postgres@localhost:5432/voicetext_ai"

    # Google Gemini Online AI Configuration (backend-only; never exposed to client)
    gemini_api_key: str = ""
    gemini_api_version: str = "v1beta"
    gemini_transcribe_model: str = "gemini-3.5-transcribe"
    gemini_model: str = "gemini-3.8-flash"
    gemini_timeout_seconds: int = Field(default=120, ge=10, le=600)
    gemini_max_retries: int = Field(default=2, ge=0, le=5)
    gemini_retry_backoff_seconds: float = Field(default=0.5, ge=0.0, le=5.0)

    # CORS
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Upload & Temporary Storage
    max_upload_size_mb: int = Field(default=25, ge=1, le=200)
    max_diarization_duration_seconds: float = Field(default=900.0, ge=60.0, le=3600.0)
    allowed_audio_extensions: str = "mp3,wav,m4a,flac,ogg,webm"
    temp_upload_dir: str = "../uploads"
    private_audio_dir: str = "../private_audio"
    output_dir: str = "../outputs"

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @property
    def cors_origins_list(self) -> List[str]:
        """Parse comma-separated CORS origins into a clean list (ensuring production frontend origin)."""
        origins = [origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()]
        if (self.app_env or "").strip().lower() == "production":
            prod_frontend = "https://voice-text-ai-smym.onrender.com"
            if prod_frontend not in origins:
                origins.append(prod_frontend)
        return origins

    @property
    def max_upload_size_bytes(self) -> int:
        """Maximum allowed upload payload size in bytes."""
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def allowed_extensions_set(self) -> Set[str]:
        """Normalized lowercase set of permitted audio file extensions."""
        return {
            ext.strip().lower().lstrip(".")
            for ext in self.allowed_audio_extensions.split(",")
            if ext.strip()
        }

    @property
    def resolved_upload_dir(self) -> Path:
        """Absolute path to the temporary upload staging directory."""
        path = Path(self.temp_upload_dir)
        return path if path.is_absolute() else (BACKEND_DIR / path).resolve()

    @property
    def resolved_conversation_audio_dir(self) -> Path:
        """Absolute path to private authenticated conversation audio storage."""
        path = Path(self.private_audio_dir)
        return path if path.is_absolute() else (BACKEND_DIR / path).resolve()

    @property
    def resolved_output_dir(self) -> Path:
        """Absolute path to the generated export directory."""
        path = Path(self.output_dir)
        return path if path.is_absolute() else (BACKEND_DIR / path).resolve()

    @property
    def gemini_configured(self) -> bool:
        """Return True if a non-placeholder Gemini API key is configured."""
        key = (self.gemini_api_key or "").strip()
        return bool(key) and key != "your-gemini-api-key-here"

    @property
    def voice_embedding_key_configured(self) -> bool:
        """Return True if dedicated VOICE_EMBEDDING_KEY is configured (required in production)."""
        key = (self.voice_embedding_key or "").strip()
        return bool(key) and key != "replace-with-voice-embedding-key"

    @property
    def effective_api_version(self) -> str:
        """Return validated Google Gemini REST API version (defaulting to v1beta)."""
        version = (self.gemini_api_version or "").strip().strip('"').strip("'").lower()
        return version if version in {"v1beta", "v1"} else "v1beta"

    @property
    def effective_transcribe_model(self) -> str:
        """Return cleaned Gemini audio transcription model ID."""
        configured = (self.gemini_transcribe_model or "").strip().strip('"').strip("'")
        return configured or "gemini-3.5-transcribe"

    @property
    def effective_text_model(self) -> str:
        """Return the configured Gemini text model for translation, summary, and transliteration."""
        configured = (self.gemini_model or "").strip().strip('"').strip("'") or "gemini-3.8-flash"
        if "transcribe" in configured.lower():
            return "gemini-3.8-flash"
        return configured

    @property
    def effective_speechbrain_model_source(self) -> str:
        """Return valid HuggingFace SpeechBrain ECAPA model identifier (auto-remaps invalid repo typo)."""
        configured = (self.speechbrain_model_source or "").strip().strip('"').strip("'")
        if not configured or configured == "speechbrain/spkrec-ecapa-tdnn":
            return "speechbrain/spkrec-ecapa-voxceleb"
        return configured


@lru_cache
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
