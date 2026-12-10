from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..deps import get_current_user, get_db
from ..models import Habit, User
from ..schemas import OverviewStatsOut
from ..services.stats import compute_overview_stats

router = APIRouter(prefix="/api/v1/stats", tags=["stats"])


@router.get("/overview", response_model=OverviewStatsOut)
def get_overview_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OverviewStatsOut:
    habits = db.scalars(
        select(Habit)
        .options(selectinload(Habit.entries))
        .where(Habit.user_id == current_user.id, Habit.deleted_at.is_(None))
    ).all()
    return OverviewStatsOut(**compute_overview_stats(list(habits)))
