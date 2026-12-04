"""Authenticated API routes for Multilingual Voice Assistant with Multi-Speaker Detection."""

from pathlib import Path
from typing import List, Optional

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Path as ApiPath,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session, sessionmaker

from api.transcription import get_client_factory
from config import Settings, get_settings
from database.db import get_db
from database.models import ConversationSegment, User
from schemas.common import ApiMessageResponse
from schemas.multilingual import (
    ConversationDetailResponse,
    ConversationExportFormat,
    ConversationListResponse,
    ConversationSegmentResponse,
    ConversationSpeakerResponse,
    ConversationStatusResponse,
    RomanizeConversationRequest,
    RomanizeSegmentRequest,
    SegmentLanguageUpdateRequest,
    SegmentUpdateRequest,
    SpeakerUpdateRequest,
    TranslateConversationRequest,
    TranslateSegmentRequest,
)
from security.auth_security import get_current_user
from services.export_service import generate_conversation_export_document
from services.gemini_service import (
    GeminiClientFactory,
    ensure_gemini_configured,
    resolve_audio_mime_type,
)
from services.multilingual_service import (
    create_conversation_record,
    delete_user_conversation,
    get_owned_conversation,
    list_user_conversations,
    process_conversation_job,
    stage_private_conversation_audio,
    to_conversation_detail,
    to_conversation_status,
    translate_all_owned_conversation_segments,
    translate_single_owned_segment,
    romanize_all_owned_conversation_segments,
    romanize_single_owned_segment,
    update_segment_language_record,
    update_segment_record,
    update_speaker_record,
)

router = APIRouter(prefix="/api/multilingual", tags=["Multilingual Assistant"])


def _session_factory_from_db(db: Session) -> sessionmaker[Session]:
    """Build a sessionmaker bound to the active request engine (PostgreSQL in prod, SQLite in tests)."""
    return sessionmaker(
        bind=db.get_bind(),
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )


@router.post(
    "/conversations",
    response_model=ConversationDetailResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Upload audio and start multi-speaker multilingual conversation job",
)
async def create_conversation(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(..., description="Audio recording (mp3, wav, m4a, mp4, flac, ogg, webm)"),
    title: Optional[str] = Form(default=None, max_length=255),
    target_language: str = Form(default="en", min_length=2, max_length=32),
    language_mode: str = Form(default="auto", min_length=2, max_length=32),
    auto_translate: bool = Form(default=True),
    duration_seconds: Optional[float] = Form(default=None, ge=0.0),
    model: Optional[str] = Form(default=None, max_length=64),
    idempotency_key: Optional[str] = Form(default=None, max_length=64),
    x_idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ConversationDetailResponse:
    """Validate audio, persist an idempotent job, and execute multi-speaker Gemini processing."""
    ensure_gemini_configured(settings)

    selected_model = (model or settings.effective_transcribe_model).strip()
    if selected_model not in {settings.effective_transcribe_model, settings.effective_text_model, "gemini-3.5-transcribe", "gemini-3.8-flash"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported transcription model '{selected_model}'.",
        )

    stored_path, safe_name, ext, size_bytes, wav_duration = await stage_private_conversation_audio(
        upload=file,
        settings=settings,
        client_duration_seconds=duration_seconds,
    )
    mime_type = resolve_audio_mime_type(ext)

    conv, created_new = create_conversation_record(
        db=db,
        user=current_user,
        title=title,
        source_filename=safe_name,
        stored_path=stored_path,
        mime_type=mime_type,
        file_size_bytes=size_bytes,
        duration_seconds=wav_duration if wav_duration is not None else duration_seconds,
        target_language=target_language,
        language_mode=language_mode,
        auto_translate=auto_translate,
        selected_model=selected_model,
        idempotency_key=idempotency_key or x_idempotency_key,
    )

    if created_new:
        session_factory = _session_factory_from_db(db)
        background_tasks.add_task(
            process_conversation_job,
            conversation_id=conv.id,
            session_factory=session_factory,
            settings=settings,
            client_factory=client_factory,
        )

    fresh = get_owned_conversation(db, user_id=current_user.id, conversation_id=conv.id, load_details=True)
    return to_conversation_detail(fresh)


@router.get(
    "/conversations",
    response_model=ConversationListResponse,
    summary="List logged-in user's multilingual conversations and stats",
)
def get_conversations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationListResponse:
    """Return user conversation history and summary metrics."""
    stats, items = list_user_conversations(db, user_id=current_user.id)
    return ConversationListResponse(total=len(items), stats=stats, items=items)


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    summary="Get multilingual conversation details, speakers, and ordered segments",
)
def get_conversation_detail(
    conversation_id: int = ApiPath(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailResponse:
    conv = get_owned_conversation(
        db,
        user_id=current_user.id,
        conversation_id=conversation_id,
        load_details=True,
    )
    return to_conversation_detail(conv)


@router.get(
    "/conversations/{conversation_id}/status",
    response_model=ConversationStatusResponse,
    summary="Poll stage-based processing progress for a conversation",
)
def get_conversation_status(
    conversation_id: int = ApiPath(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationStatusResponse:
    conv = get_owned_conversation(db, user_id=current_user.id, conversation_id=conversation_id)
    return to_conversation_status(conv)


@router.get(
    "/conversations/{conversation_id}/segments",
    response_model=List[ConversationSegmentResponse],
    summary="Return ordered speaker-attributed segments for a conversation",
)
def get_conversation_segments(
    conversation_id: int = ApiPath(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> List[ConversationSegmentResponse]:
    conv = get_owned_conversation(
        db,
        user_id=current_user.id,
        conversation_id=conversation_id,
        load_details=True,
    )
    return to_conversation_detail(conv).segments


@router.get(
    "/conversations/{conversation_id}/audio",
    summary="Stream stored private audio file to owning authenticated user",
)
def get_conversation_audio(
    conversation_id: int = ApiPath(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> FileResponse:
    conv = get_owned_conversation(db, user_id=current_user.id, conversation_id=conversation_id)
    if not conv.audio_path or not Path(conv.audio_path).is_file():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Audio recording is not available on temporary storage; saved transcript remains intact.",
        )
    return FileResponse(
        path=conv.audio_path,
        media_type=conv.audio_mime_type or "audio/mpeg",
        filename=conv.source_filename,
    )


@router.post(
    "/conversations/{conversation_id}/retry",
    response_model=ConversationStatusResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Retry processing a failed conversation using its stored audio",
)
def retry_conversation(
    background_tasks: BackgroundTasks,
    conversation_id: int = ApiPath(..., ge=1),
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> ConversationStatusResponse:
    ensure_gemini_configured(settings)
    conv = get_owned_conversation(db, user_id=current_user.id, conversation_id=conversation_id)
    if not conv.audio_path or not Path(conv.audio_path).is_file():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Original audio is no longer available to retry. Please re-upload the recording.",
        )
    conv.status = "queued"
    conv.current_stage = "uploading"
    conv.error_message = None
    db.commit()
    db.refresh(conv)

    session_factory = _session_factory_from_db(db)
    background_tasks.add_task(
        process_conversation_job,
        conversation_id=conv.id,
        session_factory=session_factory,
        settings=settings,
        client_factory=client_factory,
    )
    return to_conversation_status(conv)


@router.delete(
    "/conversations/{conversation_id}",
    response_model=ApiMessageResponse,
    summary="Delete a multilingual conversation and its private audio file",
)
def remove_conversation(
    conversation_id: int = ApiPath(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApiMessageResponse:
    delete_user_conversation(db, user_id=current_user.id, conversation_id=conversation_id)
    return ApiMessageResponse(message="Conversation deleted successfully.")


@router.patch(
    "/speakers/{speaker_id}",
    response_model=ConversationSpeakerResponse,
    summary="Rename a speaker or update speaker language preference",
)
def patch_speaker(
    payload: SpeakerUpdateRequest,
    speaker_id: int = ApiPath(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationSpeakerResponse:
    return update_speaker_record(
        db,
        user_id=current_user.id,
        speaker_id=speaker_id,
        display_name=payload.display_name,
        preferred_language=payload.preferred_language,
    )


@router.patch(
    "/segments/{segment_id}",
    response_model=ConversationSegmentResponse,
    summary="Edit segment transcription text and/or reassign speaker",
)
def patch_segment(
    payload: SegmentUpdateRequest,
    segment_id: int = ApiPath(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationSegmentResponse:
    if payload.original_text is None and payload.speaker_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Supply original_text or speaker_id to update the segment.",
        )
    return update_segment_record(
        db,
        user_id=current_user.id,
        segment_id=segment_id,
        original_text=payload.original_text,
        speaker_id=payload.speaker_id,
    )


@router.patch(
    "/segments/{segment_id}/language",
    response_model=ConversationSegmentResponse,
    summary="Correct detected language of a segment",
)
def patch_segment_language(
    payload: SegmentLanguageUpdateRequest,
    segment_id: int = ApiPath(..., ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationSegmentResponse:
    return update_segment_language_record(
        db,
        user_id=current_user.id,
        segment_id=segment_id,
        language=payload.language,
    )


@router.post(
    "/conversations/{conversation_id}/translate",
    response_model=ConversationDetailResponse,
    summary="Translate all eligible segments of a conversation",
)
def translate_conversation(
    payload: TranslateConversationRequest,
    conversation_id: int = ApiPath(..., ge=1),
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailResponse:
    return translate_all_owned_conversation_segments(
        db,
        user_id=current_user.id,
        conversation_id=conversation_id,
        target_language=payload.target_language,
        force=payload.force,
        settings=settings,
        client_factory=client_factory,
    )


@router.post(
    "/segments/{segment_id}/translate",
    response_model=ConversationSegmentResponse,
    summary="Translate or retranslate an individual segment",
)
def translate_segment(
    payload: TranslateSegmentRequest,
    segment_id: int = ApiPath(..., ge=1),
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationSegmentResponse:
    return translate_single_owned_segment(
        db,
        user_id=current_user.id,
        segment_id=segment_id,
        target_language=payload.target_language,
        settings=settings,
        client_factory=client_factory,
    )


@router.post(
    "/conversations/{conversation_id}/romanize",
    response_model=ConversationDetailResponse,
    summary="Romanize all eligible segments of a conversation into Latin script",
)
def romanize_conversation(
    payload: Optional[RomanizeConversationRequest] = None,
    conversation_id: int = ApiPath(..., ge=1),
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailResponse:
    return romanize_all_owned_conversation_segments(
        db,
        user_id=current_user.id,
        conversation_id=conversation_id,
        force=payload.force if payload else False,
        settings=settings,
        client_factory=client_factory,
    )


@router.post(
    "/segments/{segment_id}/romanize",
    response_model=ConversationSegmentResponse,
    summary="Romanize or re-romanize an individual segment into Latin script",
)
def romanize_segment(
    payload: Optional[RomanizeSegmentRequest] = None,
    segment_id: int = ApiPath(..., ge=1),
    settings: Settings = Depends(get_settings),
    client_factory: GeminiClientFactory = Depends(get_client_factory),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationSegmentResponse:
    return romanize_single_owned_segment(
        db,
        user_id=current_user.id,
        segment_id=segment_id,
        language=payload.language if payload else None,
        settings=settings,
        client_factory=client_factory,
    )


@router.get(
    "/conversations/{conversation_id}/export",
    summary="Export conversation as TXT, PDF, DOCX, SRT, or VTT",
)
def export_conversation(
    conversation_id: int = ApiPath(..., ge=1),
    format: ConversationExportFormat = Query(default="txt"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    conv = get_owned_conversation(
        db,
        user_id=current_user.id,
        conversation_id=conversation_id,
        load_details=True,
    )
    detail = to_conversation_detail(conv)
    if not detail.segments:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Conversation does not contain transcribed segments to export yet.",
        )
    content, media_type, filename = generate_conversation_export_document(detail, format)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
