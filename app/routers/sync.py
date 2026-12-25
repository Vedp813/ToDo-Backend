from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..deps import get_current_user, get_db
from ..models import Habit, HabitEntry, User, new_uuid, utcnow
from ..schemas import SyncRequest, SyncResponse
from ..services.stats import habit_to_dict, serialize_frequency_days

router = APIRouter(prefix="/api/v1/sync", tags=["sync"])


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


@router.post("", response_model=SyncResponse)
def sync_data(
    payload: SyncRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SyncResponse:
    """
    Offline-first bidirectional sync using Last-Write-Wins (updated_at timestamps).
    Clients send their local habits & entries; server merges newer changes and returns
    the authoritative full state for this user.
    """
    existing_habits = db.scalars(
        select(Habit)
        .options(selectinload(Habit.entries))
        .where(Habit.user_id == current_user.id)
    ).all()
    habits_by_id: dict[str, Habit] = {h.id: h for h in existing_habits}
    id_remap: dict[str, str] = {}

    merged_habits = 0
    merged_entries = 0

    for item in payload.habits:
        incoming_updated = _as_utc(item.updated_at)
        target_id = item.id
        existing = habits_by_id.get(target_id)

        # Guard against global PK collision if user imported a JSON backup from another user/account
        if existing is None:
            remapped_id = f"{current_user.id[:8]}_{item.id}"[:64]
            if remapped_id in habits_by_id:
                target_id = remapped_id
                existing = habits_by_id[remapped_id]
                id_remap[item.id] = target_id
            elif db.get(Habit, target_id) is not None:
                target_id = remapped_id
                id_remap[item.id] = target_id

        if existing is None:
            new_habit = Habit(
                id=target_id,
                user_id=current_user.id,
                name=item.name.strip(),
                description=item.description.strip(),
                icon=item.icon,
                color=item.color,
                tracking_type=item.tracking_type,
                habit_mode=item.habit_mode,
                target_value=item.target_value,
                unit=item.unit.strip(),
                frequency_type=item.frequency_type,
                frequency_target=item.frequency_target,
                frequency_days=serialize_frequency_days(item.frequency_days),
                category=item.category.strip() or "General",
                reminder_time=item.reminder_time,
                sort_order=item.sort_order,
                is_archived=item.is_archived,
                created_at=_as_utc(item.created_at),
                updated_at=incoming_updated,
                deleted_at=_as_utc(item.deleted_at) if item.deleted_at else None,
            )
            db.add(new_habit)
            habits_by_id[new_habit.id] = new_habit
            merged_habits += 1
        elif incoming_updated > _as_utc(existing.updated_at):
            existing.name = item.name.strip()
            existing.description = item.description.strip()
            existing.icon = item.icon
            existing.color = item.color
            existing.tracking_type = item.tracking_type
            existing.habit_mode = item.habit_mode
            existing.target_value = item.target_value
            existing.unit = item.unit.strip()
            existing.frequency_type = item.frequency_type
            existing.frequency_target = item.frequency_target
            existing.frequency_days = serialize_frequency_days(item.frequency_days)
            existing.category = item.category.strip() or "General"
            existing.reminder_time = item.reminder_time
            existing.sort_order = item.sort_order
            existing.is_archived = item.is_archived
            existing.updated_at = incoming_updated
            existing.deleted_at = _as_utc(item.deleted_at) if item.deleted_at else None
            merged_habits += 1

    db.flush()

    # Build lookup of existing entries by (habit_id, date)
    existing_entries = db.scalars(
        select(HabitEntry).where(HabitEntry.user_id == current_user.id)
    ).all()
    entries_by_key: dict[tuple[str, str], HabitEntry] = {
        (e.habit_id, e.date): e for e in existing_entries
    }

    for entry_item in payload.entries:
        resolved_habit_id = id_remap.get(entry_item.habit_id, entry_item.habit_id)
        if resolved_habit_id not in habits_by_id:
            continue
        key = (resolved_habit_id, entry_item.date)
        incoming_updated = _as_utc(entry_item.updated_at)
        existing_entry = entries_by_key.get(key)
        if existing_entry is None:
            candidate_entry_id = entry_item.id or new_uuid()
            if resolved_habit_id != entry_item.habit_id or db.get(HabitEntry, candidate_entry_id) is not None:
                candidate_entry_id = new_uuid()
            new_entry = HabitEntry(
                id=candidate_entry_id,
                habit_id=resolved_habit_id,
                user_id=current_user.id,
                date=entry_item.date,
                value=entry_item.value,
                note=entry_item.note,
                updated_at=incoming_updated,
            )
            db.add(new_entry)
            entries_by_key[key] = new_entry
            merged_entries += 1
        elif incoming_updated > _as_utc(existing_entry.updated_at):
            existing_entry.value = entry_item.value
            existing_entry.note = entry_item.note
            existing_entry.updated_at = incoming_updated
            merged_entries += 1

    db.commit()

    # Return authoritative state (including soft-deleted habits so other devices can prune them)
    all_habits = db.scalars(
        select(Habit)
        .options(selectinload(Habit.entries))
        .where(Habit.user_id == current_user.id)
        .order_by(Habit.sort_order.asc(), Habit.created_at.asc())
    ).all()

    return SyncResponse(
        server_time=utcnow(),
        habits=[habit_to_dict(h) for h in all_habits],
        merged_habits_count=merged_habits,
        merged_entries_count=merged_entries,
    )
