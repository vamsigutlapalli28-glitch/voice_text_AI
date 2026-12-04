"""Pydantic schemas for user authentication and profile settings."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserProfileResponse(BaseModel):
    """Public user profile returned by authentication and settings endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    email: EmailStr
    role: str = "doctor"
    specialty: Optional[str] = None
    phone: Optional[str] = None
    preferred_language: str
    theme_preference: str
    default_model: str
    created_at: datetime


class AuthTokenResponse(BaseModel):
    """JWT access token and authenticated user profile."""

    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user: UserProfileResponse


class UserSettingsUpdateRequest(BaseModel):
    """Request payload to update user profile and transcription preferences."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    specialty: Optional[str] = Field(default=None, max_length=120)
    phone: Optional[str] = Field(default=None, max_length=32)
    preferred_language: Optional[str] = Field(default=None, min_length=2, max_length=16)
    theme_preference: Optional[Literal["dark-navy", "midnight-indigo"]] = None
    default_model: Optional[
        Literal[
            "gemini-3.5-transcribe",
            "gemini-3.8-flash",
        ]
    ] = None
