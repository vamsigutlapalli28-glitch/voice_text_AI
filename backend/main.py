"""Main FastAPI application entry point for VoiceText AI."""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging
import uuid

from fastapi import FastAPI, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from slowapi.util import get_remote_address
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.auth import router as auth_router
from api.consultations import router as consultations_router
from api.dashboard import router as dashboard_router
from api.languages import router as languages_router
from api.multilingual_assistant import router as multilingual_router
from api.patients import router as patients_router
from api.system import router as system_router
from api.transcription import router as transcription_router
from api.translation import router as translation_router
from api.transliteration import router as transliteration_router
from api.voice_profiles import router as voice_profiles_router
from config import get_settings
from services.gemini_service import reset_correlation_id, set_correlation_id

settings = get_settings()

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("voicetext_ai")

limiter = Limiter(
    key_func=get_remote_address,
    default_limits=[settings.rate_limit_default],
)

OPENAPI_TAGS = [
    {"name": "System", "description": "Health and diagnostics endpoints."},
    {"name": "Authentication", "description": "User registration, login, logout, and JWT profile endpoints."},
    {"name": "Transcription", "description": "Online AI audio upload, live recording, and transcript history endpoints."},
    {"name": "Languages", "description": "Supported multilingual speech-to-text language catalog."},
    {"name": "Translation", "description": "Online AI transcript translation endpoints."},
    {"name": "Transliteration", "description": "Romanized Indian language phonetic transliteration endpoints."},
    {"name": "Multilingual Assistant", "description": "Multi-speaker diarization, per-segment translation, and conversation management."},
    {"name": "Patients", "description": "Patient registration, lookup, and linkage for clinical consultations."},
    {"name": "Voice Profiles", "description": "Encrypted SpeechBrain ECAPA-TDNN doctor voiceprint enrollment and revocation."},
    {"name": "Consultations", "description": "Doctor-patient consultations, live voice matching, clinical review, and patient portal access."},
    {"name": "Dashboard", "description": "User transcription metrics and usage analytics."},
]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize required temporary storage directories on startup."""
    settings.resolved_upload_dir.mkdir(parents=True, exist_ok=True)
    settings.resolved_conversation_audio_dir.mkdir(parents=True, exist_ok=True)
    settings.resolved_output_dir.mkdir(parents=True, exist_ok=True)
    if (settings.app_env or "").strip().lower() == "production" and not settings.voice_embedding_key_configured:
        logger.warning(
            "VOICE_EMBEDDING_KEY is missing in production; doctor voiceprint enrollment/matching will be unavailable (HTTP 503)."
        )
    logger.info(
        "VoiceText AI backend starting | env=%s | api_version=%s | transcribe_model=%s | text_model=%s | voice_key_configured=%s | online_only=True",
        settings.app_env,
        settings.effective_api_version,
        settings.effective_transcribe_model,
        settings.effective_text_model,
        settings.voice_embedding_key_configured,
    )
    yield
    logger.info("VoiceText AI backend shutting down")


app = FastAPI(
    title=settings.app_name,
    description=(
        "Online-only AI-powered multilingual Speech-to-Text SaaS backend API. "
        "All transcription and translation operations run exclusively through online AI services."
    ),
    version=settings.app_version,
    openapi_tags=OPENAPI_TAGS,
    lifespan=lifespan,
)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_middleware(SlowAPIMiddleware)


@app.middleware("http")
async def correlation_id_middleware(request: Request, call_next):
    """Attach a per-request correlation ID header and bind it to logging context."""
    raw_cid = (request.headers.get("X-Request-ID") or "").strip()
    cid = raw_cid[:32] if raw_cid and raw_cid.replace("-", "").isalnum() else uuid.uuid4().hex[:12]
    token = set_correlation_id(cid)
    try:
        response = await call_next(request)
        response.headers["X-Request-ID"] = cid
        return response
    finally:
        reset_correlation_id(token)


# Register CORSMiddleware LAST so it runs outermost across all errors, preflights, and rate-limits.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)


def _error_payload(status_code: int, error_code: str, detail: object) -> dict:
    """Build a standardized JSON error body."""
    return {
        "status_code": status_code,
        "error_code": error_code,
        "detail": detail,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


def _apply_cors_on_error(request: Request, response: JSONResponse) -> JSONResponse:
    """Ensure error responses preserve allowed CORS headers even outside standard middleware flow."""
    origin = (request.headers.get("origin") or "").strip().rstrip("/")
    if origin and origin in settings.cors_origins_list:
        response.headers.setdefault("Access-Control-Allow-Origin", origin)
        response.headers.setdefault("Access-Control-Allow-Credentials", "true")
        response.headers.setdefault("Vary", "Origin")
    return response


@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """Return structured JSON for HTTP exceptions."""
    return _apply_cors_on_error(
        request,
        JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.status_code, f"HTTP_{exc.status_code}", exc.detail),
        ),
    )


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    """Return structured JSON for Pydantic/FastAPI input validation failures."""
    return _apply_cors_on_error(
        request,
        JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=_error_payload(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "VALIDATION_ERROR",
                jsonable_encoder(exc.errors()),
            ),
        ),
    )


@app.exception_handler(SQLAlchemyError)
async def database_exception_handler(request: Request, exc: SQLAlchemyError) -> JSONResponse:
    """Handle database connectivity or query errors safely without leaking DSNs."""
    logger.error("Database error: %s", type(exc).__name__)
    return _apply_cors_on_error(
        request,
        JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=_error_payload(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "DATABASE_UNAVAILABLE",
                "Database service is currently unavailable. Please verify PostgreSQL is running and configured.",
            ),
        ),
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log unexpected server errors safely without leaking internal details."""
    logger.exception("Unhandled server error: %s", exc)
    return _apply_cors_on_error(
        request,
        JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_payload(
                status.HTTP_500_INTERNAL_SERVER_ERROR,
                "INTERNAL_SERVER_ERROR",
                "An unexpected internal error occurred.",
            ),
        ),
    )


@app.get("/", tags=["System"], summary="API Root")
def root() -> dict[str, str]:
    """Root API status and documentation entry point."""
    return {
        "service": settings.app_name,
        "version": settings.app_version,
        "status": "running",
        "environment": settings.app_env,
        "docs": "/docs",
        "health": "/api/health",
    }


app.include_router(system_router)
app.include_router(auth_router)
app.include_router(transcription_router)
app.include_router(languages_router)
app.include_router(translation_router)
app.include_router(transliteration_router)
app.include_router(multilingual_router)
app.include_router(patients_router)
app.include_router(voice_profiles_router)
app.include_router(consultations_router)
app.include_router(dashboard_router)
