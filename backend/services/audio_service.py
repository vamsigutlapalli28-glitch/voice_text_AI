"""Secure temporary audio upload validation, staging, and cleanup utilities."""

from contextlib import asynccontextmanager
from dataclasses import dataclass
import logging
from pathlib import Path
from typing import AsyncIterator, Optional, Set
import uuid
import wave

from fastapi import HTTPException, UploadFile, status

from config import Settings

logger = logging.getLogger("voicetext_ai.audio")

UPLOAD_AUDIO_EXTENSIONS: Set[str] = {"mp3", "wav", "m4a", "flac", "ogg"}
LIVE_AUDIO_EXTENSIONS: Set[str] = {"mp3", "wav", "m4a", "flac", "ogg", "webm", "mp4"}

ALLOWED_AUDIO_MIME_PREFIXES = (
    "audio/",
    "video/webm",
    "video/mp4",
    "application/ogg",
    "application/octet-stream",
)

CHUNK_SIZE_BYTES = 1024 * 1024  # 1 MiB
MAX_AUDIO_DURATION_SECONDS = 3600.0  # 60 minutes max for unary Gemini transcription


@dataclass(frozen=True)
class StagedAudioFile:
    """Metadata and safe temporary path for a validated uploaded audio file."""

    temp_path: Path
    original_filename: str
    extension: str
    file_size_bytes: int
    duration_seconds: Optional[float]


def sanitize_filename(raw_filename: Optional[str]) -> str:
    """Extract a safe basename without any directory or traversal components."""
    if not raw_filename or not raw_filename.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must include a valid filename.",
        )

    # Strip both POSIX and Windows separators regardless of host OS.
    basename = raw_filename.replace("\\", "/").split("/")[-1].strip()
    if not basename or basename in {".", ".."}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid filename provided.",
        )
    return basename


def extract_and_validate_extension(filename: str, allowed_extensions: Set[str]) -> str:
    """Validate that the uploaded filename has an allowed audio extension."""
    suffix = Path(filename).suffix.lower().lstrip(".")
    if not suffix or suffix not in allowed_extensions:
        supported = ", ".join(sorted(allowed_extensions))
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported audio format '.{suffix or 'unknown'}'. Supported formats: {supported}.",
        )
    return suffix


def validate_content_type(content_type: Optional[str]) -> None:
    """Validate MIME content type if supplied by the client."""
    if not content_type:
        return
    normalized = content_type.split(";")[0].strip().lower()
    if not any(normalized.startswith(prefix) for prefix in ALLOWED_AUDIO_MIME_PREFIXES):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported media content type '{normalized}'.",
        )


def _probe_wav_duration(file_path: Path) -> Optional[float]:
    """Read audio duration in seconds for standard PCM WAV files."""
    try:
        with wave.open(str(file_path), "rb") as wav_file:
            frame_rate = wav_file.getframerate()
            frames = wav_file.getnframes()
            if frame_rate > 0:
                return round(frames / float(frame_rate), 2)
    except (wave.Error, EOFError, OSError):
        return None
    return None


def cleanup_temp_file(file_path: Optional[Path]) -> None:
    """Remove temporary staged audio file if it exists."""
    if not file_path:
        return
    try:
        if file_path.exists():
            file_path.unlink()
            logger.debug("Deleted temporary audio file: %s", file_path.name)
    except OSError as exc:
        logger.warning("Failed to remove temporary audio file %s: %s", file_path.name, exc)


@asynccontextmanager
async def stage_audio_upload(
    upload: UploadFile,
    settings: Settings,
    allowed_extensions: Optional[Set[str]] = None,
) -> AsyncIterator[StagedAudioFile]:
    """
    Validate, stream-save, and guarantee cleanup of an uploaded audio file.

    Never accepts user-supplied filesystem paths; stages files under a generated UUID
    name inside settings.resolved_upload_dir and removes them in finally.
    """
    permitted_exts = allowed_extensions or settings.allowed_extensions_set
    safe_name = sanitize_filename(upload.filename)
    ext = extract_and_validate_extension(safe_name, permitted_exts)
    validate_content_type(upload.content_type)

    upload_dir = settings.resolved_upload_dir
    upload_dir.mkdir(parents=True, exist_ok=True)
    temp_path = upload_dir / f"{uuid.uuid4().hex}.{ext}"

    total_bytes = 0
    max_bytes = settings.max_upload_size_bytes

    try:
        with temp_path.open("wb") as buffer:
            while True:
                chunk = await upload.read(CHUNK_SIZE_BYTES)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=f"Audio file exceeds the maximum allowed size of {settings.max_upload_size_mb} MB.",
                    )
                buffer.write(chunk)

        if total_bytes == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded audio file is empty.",
            )

        duration = _probe_wav_duration(temp_path) if ext == "wav" else None
        if duration is not None and duration > MAX_AUDIO_DURATION_SECONDS:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Audio recording exceeds the maximum allowed 60-minute duration.",
            )
        yield StagedAudioFile(
            temp_path=temp_path,
            original_filename=safe_name,
            extension=ext,
            file_size_bytes=total_bytes,
            duration_seconds=duration,
        )
    finally:
        await upload.close()
        cleanup_temp_file(temp_path)
