"""System health and component readiness diagnostics router (no secret exposure)."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from config import Settings, get_settings
from database.db import check_database_connection
from schemas.common import HealthResponse, VoiceReadinessResponse
from services.voice_embedding_service import SpeechBrainEcapaExtractor

router = APIRouter(prefix="/api", tags=["System"])


def _compute_voice_flags(settings: Settings) -> tuple[dict, bool, bool]:
    diag = SpeechBrainEcapaExtractor.get_runtime_diagnostics(settings)
    is_prod = (settings.app_env or "").strip().lower() == "production"
    key_ok = settings.voice_embedding_key_configured or (not is_prod)
    voice_ready = bool(diag["pytorch_available"] and diag["speechbrain_available"] and key_ok)
    return diag, key_ok, voice_ready


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Health check",
    description=(
        "Returns backend liveness along with separate database, Gemini, PyTorch, SpeechBrain, "
        "and voice-identification readiness flags without downloading ML weights or exposing secrets."
    ),
)
def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Verify backend runtime and dependency availability without triggering model downloads."""
    storage_ready = (
        settings.resolved_upload_dir.exists()
        and settings.resolved_upload_dir.is_dir()
        and settings.resolved_output_dir.exists()
        and settings.resolved_output_dir.is_dir()
    )
    db_connected = check_database_connection()
    diag, _key_ok, voice_ready = _compute_voice_flags(settings)

    return HealthResponse(
        status="healthy",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        online_only=True,
        database_connected=db_connected,
        gemini_configured=settings.gemini_configured,
        voice_embedding_key_configured=settings.voice_embedding_key_configured,
        pytorch_available=diag["pytorch_available"],
        speechbrain_available=diag["speechbrain_available"],
        voice_model_loaded=diag["voice_model_loaded"],
        voice_model_cache_ready=diag["voice_model_cache_ready"],
        voice_identification_ready=voice_ready,
        default_model=settings.gemini_transcribe_model,
        text_model=settings.gemini_model,
        storage_ready=storage_ready,
        timestamp=datetime.now(timezone.utc),
    )


@router.get(
    "/health/readiness",
    response_model=VoiceReadinessResponse,
    summary="Component readiness diagnostics",
    description="Detailed readiness status for database, Gemini, and SpeechBrain ECAPA-TDNN.",
)
def readiness_diagnostics(settings: Settings = Depends(get_settings)) -> VoiceReadinessResponse:
    """Inspect full backend, database, Gemini, and SpeechBrain readiness without exposing secrets."""
    db_connected = check_database_connection()
    diag, key_ok, voice_ready = _compute_voice_flags(settings)
    if voice_ready and diag["voice_model_loaded"]:
        voice_status = "ready"
    elif voice_ready:
        voice_status = "ready_lazy"
    elif diag["pytorch_available"] or diag["speechbrain_available"] or key_ok:
        voice_status = "degraded"
    else:
        voice_status = "unavailable"

    return VoiceReadinessResponse(
        backend_status="healthy",
        voice_status=voice_status,
        database_connected=db_connected,
        gemini_configured=settings.gemini_configured,
        voice_embedding_key_configured=settings.voice_embedding_key_configured,
        pytorch_available=diag["pytorch_available"],
        speechbrain_available=diag["speechbrain_available"],
        voice_model_loaded=diag["voice_model_loaded"],
        voice_model_cache_ready=diag["voice_model_cache_ready"],
        voice_model_source=diag["voice_model_source"],
        last_load_error=diag["last_load_error"],
        timestamp=datetime.now(timezone.utc),
    )
