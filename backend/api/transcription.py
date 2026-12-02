"""Transcription API routes powered by the online Google Gemini API and PostgreSQL."""

from datetime import date
from typing import Literal, Optional, Set

from fastapi import APIRouter, Depends, File, Form, HTTPException, Path, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from config import Settings, get_settings
from database.db import get_db
from database.models import TranscriptionMetadata, User
from schemas.advanced import (
    AnalyzeTranscriptRequest,
    AnalyzeTranscriptResponse,
    ExportTranscriptRequest,
)
from schemas.common import ApiMessageResponse
from schemas.transcription import (
    TranscriptionListResponse,
    TranscriptionRecordDetail,
    TranscriptionResponse,
)
from security.auth_security import get_current_user, get_optional_current_user
from services.analysis_service import analyze_transcript_text
from services.audio_service import (
    LIVE_AUDIO_EXTENSIONS,
    UPLOAD_AUDIO_EXTENSIONS,
    stage_audio_upload,
)
from services.export_service import generate_export_document
from services.gemini_service import GeminiClientFactory, create_gemini_client
from services.history_service import (
    delete_user_transcription,
    get_user_transcription_by_id,
    list_user_transcriptions,
    save_user_transcription,
    to_transcription_detail,
)
from services.transcription_service import transcribe_audio_file

router = APIRouter(prefix="/api", tags=["Transcription"])


def get_client_factory() -> GeminiClientFactory:
    """FastAPI dependency returning the Gemini client factory (overridable in tests)."""
    return create_gemini_client


async def _handle_audio_transcription(
    file: UploadFile,
    language: Optional[str],
    model: Optional[str],
    prompt: Optional[str],
    settings: Settings,
    client_factory: GeminiClientFactory,
    allowed_extensions: Set[str],
    transcription_mode: str,
    db: Session,
    current_user: Optional[User],
) -> TranscriptionResponse:
    """Validate, stage, transcribe online with Gemini, persist if authenticated, and clean up."""
    async with stage_audio_upload(
        upload=file,
        settings=settings,
        allowed_extensions=allowed_extensions,
    ) as staged_audio:
        result = transcribe_audio_file(
            staged_audio=staged_audio,
            settings=settings,
            language=language,
            model=model,
            prompt=prompt,
            transcription_mode=transcription_mode,
            client_factory=client_factory,
        )

    if current_user is not None:
        record = save_user_transcription(db=db, user=current_user, result=result)
        result = result.model_copy(update={"id": record.id})

    return result


@router.post(
    "/transcribe",
    response_model=TranscriptionResponse,
    summary="Transcribe an uploaded audio file",
    description=(
        "Validates an uploaded audio file (MP3, WAV, M4A, FLAC, OGG), sends it to the online "
        "Google Gemini API, cleans up the temp file, and persists history when authenticated."
    ),
)
async def transcribe_audio(
    file: UploadFile = File(..., description="Audio recording (mp3, wav, m4a, flac, ogg)"),
    language: Optional[str] = Form(default=None, description="ISO-639-1 code (e.g. en, te, hi) or 'auto'"),
    model: Optional[str] = Form(default=None, description="Online Gemini model"),
    prompt: Optional[str] = Form(default=None, description="Optional context prompt"),
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> TranscriptionResponse:
    """Upload audio for online Gemini AI transcription."""
    return await _handle_audio_transcription(
        file=file,
        language=language,
        model=model,
        prompt=prompt,
        settings=settings,
        client_factory=client_factory,
        allowed_extensions=UPLOAD_AUDIO_EXTENSIONS,
        transcription_mode="online_batch",
        db=db,
        current_user=current_user,
    )


@router.post(
    "/transcribe/live",
    response_model=TranscriptionResponse,
    summary="Transcribe recorded microphone audio",
    description=(
        "Receives a browser-recorded microphone audio clip (WebM, OGG, WAV, MP3, M4A, FLAC) "
        "and transcribes it via the online Google Gemini API in batch mode."
    ),
)
async def transcribe_live_recording(
    file: UploadFile = File(..., description="Microphone audio clip (webm, ogg, wav, mp3, m4a, flac)"),
    language: Optional[str] = Form(default=None, description="ISO-639-1 code (e.g. en, te, hi) or 'auto'"),
    model: Optional[str] = Form(default=None, description="Online Gemini model"),
    prompt: Optional[str] = Form(default=None, description="Optional context prompt"),
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> TranscriptionResponse:
    """Transcribe browser MediaRecorder audio clip via online Gemini batch processing."""
    return await _handle_audio_transcription(
        file=file,
        language=language,
        model=model,
        prompt=prompt,
        settings=settings,
        client_factory=client_factory,
        allowed_extensions=LIVE_AUDIO_EXTENSIONS,
        transcription_mode="online_microphone_batch",
        db=db,
        current_user=current_user,
    )


@router.get(
    "/transcriptions",
    response_model=TranscriptionListResponse,
    summary="List user transcriptions",
)
def list_transcriptions(
    search: Optional[str] = Query(default=None, max_length=120, description="Search filename or transcript text"),
    language: Optional[str] = Query(default=None, max_length=16, description="Filter by language code"),
    date_from: Optional[date] = Query(default=None, description="Filter records created on/after YYYY-MM-DD"),
    date_to: Optional[date] = Query(default=None, description="Filter records created on/before YYYY-MM-DD"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TranscriptionListResponse:
    """List saved transcripts owned by the authenticated user."""
    total, items = list_user_transcriptions(
        db=db,
        user_id=current_user.id,
        search=search,
        language=language,
        date_from=date_from,
        date_to=date_to,
        limit=limit,
        offset=offset,
    )
    return TranscriptionListResponse(total=total, limit=limit, offset=offset, items=items)


@router.get(
    "/transcriptions/{transcription_id}",
    response_model=TranscriptionRecordDetail,
    summary="Get transcript details by ID",
)
def get_transcription(
    transcription_id: int = Path(..., ge=1, description="Numeric transcript ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TranscriptionRecordDetail:
    """Fetch a single saved transcript owned by the authenticated user."""
    record = get_user_transcription_by_id(db=db, user_id=current_user.id, transcription_id=transcription_id)
    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription not found.",
        )
    return to_transcription_detail(record)


@router.delete(
    "/transcriptions/{transcription_id}",
    response_model=ApiMessageResponse,
    summary="Delete a transcript by ID",
)
def delete_transcription(
    transcription_id: int = Path(..., ge=1, description="Numeric transcript ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApiMessageResponse:
    """Delete a saved transcript owned by the authenticated user."""
    deleted = delete_user_transcription(db=db, user_id=current_user.id, transcription_id=transcription_id)
    if not deleted:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription not found.",
        )
    return ApiMessageResponse(message="Transcription deleted successfully.")


@router.post(
    "/analyze",
    response_model=AnalyzeTranscriptResponse,
    summary="Format punctuation, summarize, and extract keywords",
)
def analyze_transcript(
    payload: AnalyzeTranscriptRequest,
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_optional_current_user),
) -> AnalyzeTranscriptResponse:
    """Run online Gemini AI post-processing (punctuation, summary, keywords) on a transcript."""
    record = None
    if payload.transcription_id is not None:
        if current_user is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication is required to save analysis to a stored transcript.",
            )
        record = get_user_transcription_by_id(db, current_user.id, payload.transcription_id)
        if not record:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Transcription not found.",
            )

    analysis = analyze_transcript_text(
        payload=payload,
        settings=settings,
        client_factory=client_factory,
    )

    if record is not None:
        meta = record.metadata_entry
        if meta is None:
            meta = TranscriptionMetadata(transcription_id=record.id)
            db.add(meta)
        if analysis.summary is not None:
            meta.summary_text = analysis.summary
        if analysis.keywords:
            meta.keywords_json = analysis.keywords
        if analysis.formatted_text:
            record.transcript_text = analysis.formatted_text
        db.commit()

    return analysis


@router.post(
    "/export",
    summary="Export transcript payload as TXT, PDF, or DOCX",
)
def export_transcript_payload(payload: ExportTranscriptRequest) -> Response:
    """Generate and download a TXT, PDF, or DOCX document from transcript data."""
    content, media_type, download_name = generate_export_document(payload)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
    )


@router.get(
    "/transcriptions/{transcription_id}/export",
    summary="Export a saved transcript as TXT, PDF, or DOCX",
)
def export_saved_transcription(
    transcription_id: int = Path(..., ge=1),
    format: Literal["txt", "pdf", "docx"] = Query(default="txt"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Export a user-owned saved transcript in TXT, PDF, or DOCX format."""
    record = get_user_transcription_by_id(db, current_user.id, transcription_id)
    if not record:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transcription not found.",
        )

    detail = to_transcription_detail(record)
    export_req = ExportTranscriptRequest(
        format=format,
        filename=detail.filename,
        transcript_text=detail.transcript_text,
        detected_language=detail.detected_language,
        detected_language_name=detail.detected_language_name,
        selected_model=detail.selected_model,
        audio_duration=detail.audio_duration,
        summary_text=detail.summary_text,
        keywords=detail.keywords,
        translated_text=detail.translated_text,
        translated_language=detail.translated_language,
        romanized_text=detail.romanized_text,
        segments=detail.segments,
    )
    content, media_type, download_name = generate_export_document(export_req)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{download_name}"'},
    )
