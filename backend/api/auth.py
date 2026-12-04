"""Authentication and user profile API routes backed by PostgreSQL + JWT."""

import logging

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from config import Settings, get_settings
from database.db import get_db
from database.models import UsageStatistic, User
from schemas.auth import AuthTokenResponse, UserProfileResponse, UserSettingsUpdateRequest
from schemas.common import ApiMessageResponse, AuthLoginRequest, AuthRegisterRequest
from security.auth_security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)

logger = logging.getLogger("voicetext_ai.auth")

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
def register_user(
    payload: AuthRegisterRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Create a user account with bcrypt password hashing and issue a JWT."""
    normalized_email = payload.email.strip().lower()
    existing = db.query(User).filter(User.email == normalized_email).first()
    if existing:
        logger.info("Registration rejected due to duplicate email.")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        name=payload.name.strip(),
        email=normalized_email,
        password_hash=hash_password(payload.password),
        role=payload.role,
        specialty=payload.specialty.strip() if payload.specialty else None,
        phone=payload.phone.strip() if payload.phone else None,
        default_model=settings.gemini_transcribe_model,
    )
    try:
        db.add(user)
        db.flush()
        db.add(UsageStatistic(user_id=user.id))
        db.commit()
        db.refresh(user)
    except IntegrityError as exc:
        db.rollback()
        logger.warning("Duplicate email conflict during registration commit.")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc
    except SQLAlchemyError as exc:
        db.rollback()
        logger.error("Database failure during user registration: %s", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database service is currently unavailable. Please try again later.",
        ) from exc

    logger.info("Registered new user id=%s", user.id)
    token = create_access_token(
        user_id=user.id,
        email=user.email,
        token_version=user.token_version,
        settings=settings,
    )
    return AuthTokenResponse(
        access_token=token,
        expires_in_minutes=settings.access_token_expire_minutes,
        user=UserProfileResponse.model_validate(user),
    )


@router.post(
    "/login",
    response_model=AuthTokenResponse,
    summary="Authenticate user and issue JWT",
)
def login_user(
    payload: AuthLoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> AuthTokenResponse:
    """Verify credentials against stored bcrypt hash and return a JWT."""
    normalized_email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email).first()
    if not user or not verify_password(payload.password, user.password_hash):
        logger.info("Failed login attempt.")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = create_access_token(
        user_id=user.id,
        email=user.email,
        token_version=user.token_version,
        settings=settings,
    )
    return AuthTokenResponse(
        access_token=token,
        expires_in_minutes=settings.access_token_expire_minutes,
        user=UserProfileResponse.model_validate(user),
    )


@router.post(
    "/logout",
    response_model=ApiMessageResponse,
    summary="Log out current user session",
)
def logout_user(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ApiMessageResponse:
    """Invalidate active JWTs for this user by incrementing token_version."""
    current_user.token_version += 1
    db.commit()
    return ApiMessageResponse(message="Successfully logged out.")


@router.get(
    "/me",
    response_model=UserProfileResponse,
    summary="Get authenticated user profile",
)
def get_current_user_profile(
    current_user: User = Depends(get_current_user),
) -> UserProfileResponse:
    """Return the authenticated user's profile and preferences."""
    return UserProfileResponse.model_validate(current_user)


@router.patch(
    "/me",
    response_model=UserProfileResponse,
    summary="Update authenticated user profile and preferences",
)
def update_current_user_profile(
    payload: UserSettingsUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    """Update profile name, preferred language, theme, or default transcription model."""
    if payload.name is not None:
        current_user.name = payload.name.strip()
    if payload.specialty is not None:
        current_user.specialty = payload.specialty.strip() or None
    if payload.phone is not None:
        current_user.phone = payload.phone.strip() or None
    if payload.preferred_language is not None:
        current_user.preferred_language = payload.preferred_language.strip().lower()
    if payload.theme_preference is not None:
        current_user.theme_preference = payload.theme_preference
    if payload.default_model is not None:
        current_user.default_model = payload.default_model

    db.commit()
    db.refresh(current_user)
    return UserProfileResponse.model_validate(current_user)
