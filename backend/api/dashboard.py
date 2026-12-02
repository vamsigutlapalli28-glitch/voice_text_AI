"""Dashboard analytics API routes backed by PostgreSQL."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from database.db import get_db
from database.models import User
from schemas.dashboard import DashboardStatsResponse
from security.auth_security import get_current_user
from services.history_service import get_user_dashboard_stats

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


@router.get(
    "/stats",
    response_model=DashboardStatsResponse,
    summary="Retrieve user dashboard usage statistics",
)
def get_dashboard_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> DashboardStatsResponse:
    """Return authenticated user's transcription counts, audio duration, and language stats."""
    return get_user_dashboard_stats(db=db, user_id=current_user.id)
