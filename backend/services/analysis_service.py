"""Online AI post-processing for punctuation formatting, summarization, and keywords."""

from datetime import datetime, timezone
from typing import List, Optional

from fastapi import HTTPException, status
from pydantic import BaseModel, Field

from config import Settings
from schemas.advanced import AnalyzeTranscriptRequest, AnalyzeTranscriptResponse
from services.gemini_service import (
    GeminiClientFactory,
    create_gemini_client,
    generate_gemini_json,
)


class _GeminiAnalysisSchema(BaseModel):
    formatted_text: Optional[str] = None
    summary: Optional[str] = None
    keywords: List[str] = Field(default_factory=list)


def analyze_transcript_text(
    payload: AnalyzeTranscriptRequest,
    settings: Settings,
    client_factory: GeminiClientFactory = create_gemini_client,
) -> AnalyzeTranscriptResponse:
    """Run online Gemini AI punctuation formatting, summarization, and keyword extraction."""
    if not (payload.include_punctuation or payload.include_summary or payload.include_keywords):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Select at least one analysis task (punctuation, summary, or keywords).",
        )

    instructions = [
        "Analyze the transcript provided by the user and respond strictly as a valid JSON object.",
        "Include only the requested fields:",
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

    model_used = settings.effective_text_model
    parsed = generate_gemini_json(
        settings=settings,
        model=model_used,
        system_instruction="\n".join(instructions),
        user_prompt=payload.text,
        response_schema=_GeminiAnalysisSchema,
        temperature=0.1,
        operation="analysis",
        client_factory=client_factory,
    )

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
        model_used=model_used,
        created_at=datetime.now(timezone.utc),
    )
