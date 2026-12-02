"""System health and diagnostics router."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from config import Settings, get_settings
from schemas.common import HealthResponse

router = APIRouter(prefix="/api", tags=["System"])


@router.get(
    "/health",
    response_model=HealthResponse,
    summary="Health check",
    description="Returns service health, online-only architecture status, and configuration readiness.",
)
def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Verify backend runtime readiness without exposing any secrets."""
    storage_ready = (
        settings.resolved_upload_dir.exists()
        and settings.resolved_upload_dir.is_dir()
        and settings.resolved_output_dir.exists()
        and settings.resolved_output_dir.is_dir()
    )

    return HealthResponse(
        status="healthy",
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        online_only=True,
        gemini_configured=settings.gemini_configured,
        default_model=settings.gemini_transcribe_model,
        text_model=settings.gemini_model,
        storage_ready=storage_ready,
        timestamp=datetime.now(timezone.utc),
    )
