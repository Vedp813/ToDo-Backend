from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..deps import get_current_user, get_db
from ..models import Habit, HabitEntry, User, allocate_sync_seq, new_uuid, utcnow
from ..schemas import (
    HabitCreate,
    HabitEntryOut,
    HabitEntryUpsert,
    HabitOut,
    HabitStatsOut,
    HabitUpdate,
    ReorderRequest,
)
from ..services.stats import compute_habit_stats, habit_to_dict, serialize_frequency_days

router = APIRouter(prefix="/api/v1/habits", tags=["habits"])


def _get_user_habit(db: Session, user_id: str, habit_id: str) -> Habit:
    habit = db.scalar(
        select(Habit)
        .options(selectinload(Habit.entries))
        .where(Habit.id == habit_id, Habit.user_id == user_id, Habit.deleted_at.is_(None))
    )
    if habit is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Habit not found")
    return habit


@router.get("", response_model=list[HabitOut])
def list_habits(
    include_archived: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = (
        select(Habit)
        .options(selectinload(Habit.entries))
        .where(Habit.user_id == current_user.id, Habit.deleted_at.is_(None))
        .order_by(Habit.sort_order.asc(), Habit.created_at.asc())
    )
    if not include_archived:
        stmt = stmt.where(Habit.is_archived.is_(False))

    habits = db.scalars(stmt).all()
    return [habit_to_dict(h) for h in habits]


@router.post("", response_model=HabitOut, status_code=status.HTTP_201_CREATED)
def create_habit(
    payload: HabitCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    habit_id = payload.id or new_uuid()
    existing = db.get(Habit, habit_id)
    if existing is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Habit ID already exists")

    now = utcnow()
    habit = Habit(
        id=habit_id,
        user_id=current_user.id,
        name=payload.name.strip(),
        description=payload.description.strip(),
        icon=payload.icon,
        color=payload.color,
        tracking_type=payload.tracking_type,
        habit_mode=payload.habit_mode,
        target_value=payload.target_value,
        unit=payload.unit.strip(),
        frequency_type=payload.frequency_type,
        frequency_target=payload.frequency_target,
        frequency_days=serialize_frequency_days(payload.frequency_days),
        category=payload.category.strip() or "General",
        reminder_time=payload.reminder_time,
        quit_started_at=payload.quit_started_at or (now if payload.habit_mode == "quit" else None),
        last_slip_at=payload.last_slip_at,
        streak_shields=payload.streak_shields,
        last_shield_milestone=payload.last_shield_milestone,
        paused_until=payload.paused_until,
        health_metric=payload.health_metric,
        sort_order=payload.sort_order,
        is_archived=payload.is_archived,
        sync_seq=allocate_sync_seq(current_user),
    )
    db.add(habit)
    db.commit()
    db.refresh(habit)
    return habit_to_dict(habit)


@router.get("/{habit_id}", response_model=HabitOut)
def get_habit(
    habit_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    habit = _get_user_habit(db, current_user.id, habit_id)
    return habit_to_dict(habit)


@router.patch("/{habit_id}", response_model=HabitOut)
def update_habit(
    habit_id: str,
    payload: HabitUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    habit = _get_user_habit(db, current_user.id, habit_id)
    updates = payload.model_dump(exclude_unset=True)

    if "frequency_days" in updates and updates["frequency_days"] is not None:
        updates["frequency_days"] = serialize_frequency_days(updates["frequency_days"])

    for field, value in updates.items():
        if isinstance(value, str):
            value = value.strip()
        setattr(habit, field, value)

    habit.updated_at = utcnow()
    habit.sync_seq = allocate_sync_seq(current_user)
    db.commit()
    db.refresh(habit)
    return habit_to_dict(habit)


@router.delete("/{habit_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_habit(
    habit_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    habit = _get_user_habit(db, current_user.id, habit_id)
    now = utcnow()
    habit.deleted_at = now
    habit.updated_at = now
    habit.sync_seq = allocate_sync_seq(current_user)
    db.commit()


@router.post("/reorder", status_code=status.HTTP_200_OK)
def reorder_habits(
    payload: ReorderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    habits = db.scalars(
        select(Habit).where(Habit.user_id == current_user.id, Habit.deleted_at.is_(None))
    ).all()
    by_id = {h.id: h for h in habits}
    now = utcnow()
    for idx, hid in enumerate(payload.ordered_ids):
        if hid in by_id:
            by_id[hid].sort_order = idx
            by_id[hid].updated_at = now
            by_id[hid].sync_seq = allocate_sync_seq(current_user)
    db.commit()
    return {"status": "ok", "count": len(payload.ordered_ids)}


@router.put("/{habit_id}/entries", response_model=HabitEntryOut)
def upsert_entry(
    habit_id: str,
    payload: HabitEntryUpsert,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> HabitEntryOut:
    habit = _get_user_habit(db, current_user.id, habit_id)
    entry = db.scalar(
        select(HabitEntry).where(
            HabitEntry.habit_id == habit.id,
            HabitEntry.date == payload.date,
        )
    )
    now = utcnow()
    if entry is None:
        entry = HabitEntry(
            habit_id=habit.id,
            user_id=current_user.id,
            date=payload.date,
            value=payload.value,
            entry_kind=payload.entry_kind,
            trigger_tag=payload.trigger_tag,
            note=payload.note,
            deleted_at=None,
            updated_at=now,
            sync_seq=allocate_sync_seq(current_user),
        )
        db.add(entry)
    else:
        entry.value = payload.value
        entry.entry_kind = payload.entry_kind
        entry.trigger_tag = payload.trigger_tag
        entry.note = payload.note
        entry.deleted_at = None
        entry.updated_at = now
        entry.sync_seq = allocate_sync_seq(current_user)

    habit.updated_at = now
    habit.sync_seq = allocate_sync_seq(current_user)
    db.commit()
    db.refresh(entry)
    return HabitEntryOut.model_validate(entry)


@router.get("/{habit_id}/stats", response_model=HabitStatsOut)
def get_habit_stats(
    habit_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> HabitStatsOut:
    habit = _get_user_habit(db, current_user.id, habit_id)
    return HabitStatsOut(**compute_habit_stats(habit))
