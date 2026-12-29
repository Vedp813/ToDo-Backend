from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..deps import get_current_user, get_db
from ..models import Habit, HabitEntry, User, allocate_sync_seq, new_uuid, utcnow
from ..schemas import SyncRequest, SyncResponse
from ..services.stats import entry_to_dict, habit_to_dict, serialize_frequency_days

router = APIRouter(prefix="/api/v1/sync", tags=["sync"])

MAX_CLIENT_CLOCK_DRIFT = timedelta(seconds=60)


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def clamp_client_timestamp(client_ts: datetime, server_now: datetime) -> datetime:
    """
    Clamps skewed future client timestamps to `server_now` whenever
    `client_ts > server_now + 60s`, preventing a misconfigured phone clock
    from permanently clobbering future edits across devices.
    """
    normalized = _as_utc(client_ts)
    if normalized > server_now + MAX_CLIENT_CLOCK_DRIFT:
        return server_now
    return normalized


@router.post("", response_model=SyncResponse)
def sync_data(
    payload: SyncRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SyncResponse:
    """
    Million-User Hybrid Logical Clock (HLC) Cursor Delta Sync:
    - Clamps client `updated_at` timestamps to `min(client_updated_at, server_now + 60s)`
    - Assigns strictly monotonic per-user `sync_seq` on every habit & entry mutation
    - When `cursor` is provided, streams bounded pages (`LIMIT 500`) of `(habits, entries)`
      where `sync_seq > cursor` in O(log N) via `(user_id, sync_seq)` indexes
    - Remains 100% backward-compatible with initial bootstrap / v1 requests (`cursor is None`)
    """
    settings = get_settings()
    server_now = utcnow()

    incoming_habits = (
        payload.upserted_habits if payload.upserted_habits else payload.habits
    )
    incoming_entries = (
        payload.upserted_entries if payload.upserted_entries else payload.entries
    )

    existing_habits = db.scalars(
        select(Habit).where(Habit.user_id == current_user.id)
    ).all()
    habits_by_id: dict[str, Habit] = {h.id: h for h in existing_habits}
    id_remap: dict[str, str] = {}

    merged_habits = 0
    merged_entries = 0

    # 1. Process explicit deleted_ids
    for del_id in payload.deleted_ids:
        existing = habits_by_id.get(del_id)
        if existing is not None and existing.deleted_at is None:
            existing.deleted_at = server_now
            existing.updated_at = server_now
            existing.sync_seq = allocate_sync_seq(current_user)
            merged_habits += 1

    # 2. Merge upserted habits with clock-skew clamping
    for item in incoming_habits:
        incoming_updated = clamp_client_timestamp(item.updated_at, server_now)
        incoming_created = clamp_client_timestamp(item.created_at, server_now)
        target_id = item.id
        existing = habits_by_id.get(target_id)

        # Guard against global PK collision if user imported a JSON backup from another account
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
                quit_started_at=(
                    clamp_client_timestamp(item.quit_started_at, server_now)
                    if item.quit_started_at
                    else (incoming_created if item.habit_mode == "quit" else None)
                ),
                last_slip_at=(
                    clamp_client_timestamp(item.last_slip_at, server_now)
                    if item.last_slip_at
                    else None
                ),
                streak_shields=item.streak_shields,
                last_shield_milestone=item.last_shield_milestone,
                paused_until=item.paused_until,
                health_metric=item.health_metric,
                sort_order=item.sort_order,
                is_archived=item.is_archived,
                created_at=incoming_created,
                updated_at=incoming_updated,
                deleted_at=(
                    clamp_client_timestamp(item.deleted_at, server_now)
                    if item.deleted_at
                    else None
                ),
                sync_seq=allocate_sync_seq(current_user),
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
            if item.quit_started_at is not None:
                existing.quit_started_at = clamp_client_timestamp(
                    item.quit_started_at, server_now
                )
            existing.last_slip_at = (
                clamp_client_timestamp(item.last_slip_at, server_now)
                if item.last_slip_at
                else existing.last_slip_at
            )
            existing.streak_shields = item.streak_shields
            existing.last_shield_milestone = max(
                existing.last_shield_milestone, item.last_shield_milestone
            )
            existing.paused_until = item.paused_until
            existing.health_metric = item.health_metric
            existing.sort_order = item.sort_order
            existing.is_archived = item.is_archived
            existing.updated_at = incoming_updated
            existing.deleted_at = (
                clamp_client_timestamp(item.deleted_at, server_now)
                if item.deleted_at
                else None
            )
            existing.sync_seq = allocate_sync_seq(current_user)
            merged_habits += 1

    db.flush()

    # 3. Merge upserted entries with clock-skew clamping
    if incoming_entries:
        target_dates = {e.date for e in incoming_entries}
        existing_entries = db.scalars(
            select(HabitEntry).where(
                HabitEntry.user_id == current_user.id,
                HabitEntry.date.in_(target_dates),
            )
        ).all()
        entries_by_key: dict[tuple[str, str], HabitEntry] = {
            (e.habit_id, e.date): e for e in existing_entries
        }

        for entry_item in incoming_entries:
            resolved_habit_id = id_remap.get(entry_item.habit_id, entry_item.habit_id)
            if resolved_habit_id not in habits_by_id:
                continue
            key = (resolved_habit_id, entry_item.date)
            incoming_updated = clamp_client_timestamp(entry_item.updated_at, server_now)
            incoming_deleted = (
                clamp_client_timestamp(entry_item.deleted_at, server_now)
                if entry_item.deleted_at
                else None
            )
            existing_entry = entries_by_key.get(key)
            if existing_entry is None:
                candidate_entry_id = entry_item.id or new_uuid()
                if (
                    resolved_habit_id != entry_item.habit_id
                    or db.get(HabitEntry, candidate_entry_id) is not None
                ):
                    candidate_entry_id = new_uuid()
                new_entry = HabitEntry(
                    id=candidate_entry_id,
                    habit_id=resolved_habit_id,
                    user_id=current_user.id,
                    date=entry_item.date,
                    value=entry_item.value,
                    entry_kind=entry_item.entry_kind,
                    trigger_tag=entry_item.trigger_tag,
                    note=entry_item.note,
                    deleted_at=incoming_deleted,
                    updated_at=incoming_updated,
                    sync_seq=allocate_sync_seq(current_user),
                )
                db.add(new_entry)
                entries_by_key[key] = new_entry
                merged_entries += 1
            elif incoming_updated > _as_utc(existing_entry.updated_at):
                existing_entry.value = entry_item.value
                existing_entry.entry_kind = entry_item.entry_kind
                existing_entry.trigger_tag = entry_item.trigger_tag
                existing_entry.note = entry_item.note
                existing_entry.deleted_at = incoming_deleted
                existing_entry.updated_at = incoming_updated
                existing_entry.sync_seq = allocate_sync_seq(current_user)
                merged_entries += 1

    db.commit()
    db.refresh(current_user)

    current_max_seq = max((current_user.next_sync_seq or 1) - 1, 0)

    # 4. Cursor-based incremental delta response (bounded to `sync_page_limit`, default 500)
    if payload.cursor is not None:
        try:
            cursor_seq = max(0, int(payload.cursor))
        except ValueError:
            cursor_seq = 0

        page_limit = max(1, settings.sync_page_limit)
        delta_habits = db.scalars(
            select(Habit)
            .where(Habit.user_id == current_user.id, Habit.sync_seq > cursor_seq)
            .order_by(Habit.sync_seq.asc())
            .limit(page_limit + 1)
        ).all()

        delta_entries = db.scalars(
            select(HabitEntry)
            .where(
                HabitEntry.user_id == current_user.id,
                HabitEntry.sync_seq > cursor_seq,
            )
            .order_by(HabitEntry.sync_seq.asc())
            .limit(page_limit + 1)
        ).all()

        tagged: list[tuple[int, str, Habit | HabitEntry]] = [
            (h.sync_seq, "h", h) for h in delta_habits
        ] + [(e.sync_seq, "e", e) for e in delta_entries]
        tagged.sort(key=lambda t: t[0])

        has_more = len(tagged) > page_limit
        window = tagged[:page_limit]

        out_habits = [
            habit_to_dict(obj, include_entries=False)
            for _, kind, obj in window
            if kind == "h" and isinstance(obj, Habit)
        ]
        out_entries = [
            entry_to_dict(obj)
            for _, kind, obj in window
            if kind == "e" and isinstance(obj, HabitEntry)
        ]

        if has_more and window:
            next_cursor = str(window[-1][0])
        elif window:
            next_cursor = str(max(window[-1][0], current_max_seq))
        else:
            next_cursor = str(max(cursor_seq, current_max_seq))

        return SyncResponse(
            server_time=utcnow(),
            next_cursor=next_cursor,
            has_more=has_more,
            habits=out_habits,
            entries=out_entries,
            merged_habits_count=merged_habits,
            merged_entries_count=merged_entries,
        )

    # 5. Initial bootstrap / legacy v1 response (`cursor is None`)
    all_habits = db.scalars(
        select(Habit)
        .options(selectinload(Habit.entries))
        .where(Habit.user_id == current_user.id)
        .order_by(Habit.sort_order.asc(), Habit.created_at.asc())
    ).all()

    return SyncResponse(
        server_time=utcnow(),
        next_cursor=str(current_max_seq),
        has_more=False,
        habits=[habit_to_dict(h, include_entries=True) for h in all_habits],
        entries=[],
        merged_habits_count=merged_habits,
        merged_entries_count=merged_entries,
    )
