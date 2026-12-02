"""Pydantic schemas for user dashboard statistics and audio duration analytics."""

from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel


class LanguageStatItem(BaseModel):
    """Per-language count and share of user transcriptions."""

    language_code: str
    language_name: str
    count: int
    percent: int


class ModelUsageItem(BaseModel):
    """Per-model usage breakdown."""

    model: str
    count: int
    total_audio_seconds: float


class DailyActivityItem(BaseModel):
    """Daily audio duration and transcription count bucket."""

    date: str
    transcriptions: int
    audio_seconds: float


class RecentTranscriptionItem(BaseModel):
    """Compact summary item for the dashboard activity feed."""

    id: int
    filename: str
    transcript_preview: str
    detected_language: Optional[str] = None
    detected_language_name: Optional[str] = None
    selected_model: str
    audio_duration: Optional[float] = None
    created_at: datetime


class DashboardStatsResponse(BaseModel):
    """Aggregated user statistics returned by GET /api/dashboard/stats."""

    total_transcriptions: int
    total_audio_seconds: float
    average_audio_seconds: float
    longest_audio_seconds: float
    total_words: int
    language_count: int
    language_stats: List[LanguageStatItem]
    model_usage: List[ModelUsageItem]
    daily_activity: List[DailyActivityItem]
    recent_transcriptions: List[RecentTranscriptionItem]
