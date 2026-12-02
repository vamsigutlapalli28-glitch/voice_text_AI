"""Online AI post-processing for punctuation formatting, summarization, and keywords."""

from datetime import datetime, timezone
import json
import logging
from typing import List

from fastapi import HTTPException, status

from config import Settings
from schemas.advanced import AnalyzeTranscriptRequest, AnalyzeTranscriptResponse
from services.transcription_service import ClientFactory, create_openai_client
from services.translation_service import execute_openai_chat_completion

logger = logging.getLogger("voicetext_ai.analysis")


def analyze_transcript_text(
    payload: AnalyzeTranscriptRequest,
    settings: Settings,
    client_factory: ClientFactory = create_openai_client,
) -> AnalyzeTranscriptResponse:
    """Run online AI punctuation formatting, summarization, and keyword extraction."""
    if not (payload.include_punctuation or payload.include_summary or payload.include_keywords):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Select at least one analysis task (punctuation, summary, or keywords).",
        )

    instructions = [
        "Analyze the transcript provided by the user and respond strictly as a valid JSON object.",
        "Include only the requested keys:",
    ]
    if payload.include_punctuation:
        instructions.append(
            '- "formatted_text": string with clean punctuation, capitalization, and paragraph breaks without altering spoken meaning.'
        )
    if payload.include_summary:
        instructions.append(
            '- "summary": concise 2-4 sentence summary accurately reflecting only facts present in the transcript.'
        )
    if payload.include_keywords:
        instructions.append(
            '- "keywords": array of 5 to 8 concise topic keywords or key phrases extracted from the transcript.'
        )

    raw_json = execute_openai_chat_completion(
        settings=settings,
        system_prompt="\n".join(instructions),
        user_content=payload.text,
        json_mode=True,
        client_factory=client_factory,
    )

    try:
        parsed = json.loads(raw_json)
    except json.JSONDecodeError as exc:
        logger.warning("AI analysis returned non-JSON payload: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Online AI analysis returned an invalid structured response.",
        ) from exc

    formatted_text = parsed.get("formatted_text") if payload.include_punctuation else None
    summary = parsed.get("summary") if payload.include_summary else None
    raw_keywords = parsed.get("keywords") if payload.include_keywords else []
    keywords: List[str] = [
        str(kw).strip() for kw in (raw_keywords or []) if str(kw).strip()
    ][:12]

    return AnalyzeTranscriptResponse(
        transcription_id=payload.transcription_id,
        formatted_text=formatted_text.strip() if isinstance(formatted_text, str) else None,
        summary=summary.strip() if isinstance(summary, str) else None,
        keywords=keywords,
        model_used=settings.openai_chat_model,
        created_at=datetime.now(timezone.utc),
    )
