from __future__ import annotations

from datetime import date, timedelta

from ..models import Habit, HabitEntry


def parse_frequency_days(raw: str) -> list[int]:
    if not raw:
        return [1, 2, 3, 4, 5, 6, 7]
    out: list[int] = []
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            val = int(part)
            if 1 <= val <= 7:
                out.append(val)
    return sorted(set(out)) or [1, 2, 3, 4, 5, 6, 7]


def serialize_frequency_days(days: list[int]) -> str:
    cleaned = sorted({d for d in days if 1 <= d <= 7})
    if not cleaned:
        cleaned = [1, 2, 3, 4, 5, 6, 7]
    return ",".join(str(d) for d in cleaned)


def entry_to_dict(entry: HabitEntry) -> dict:
    return {
        "id": entry.id,
        "habit_id": entry.habit_id,
        "date": entry.date,
        "value": entry.value,
        "entry_kind": entry.entry_kind or "progress",
        "trigger_tag": entry.trigger_tag,
        "note": entry.note,
        "deleted_at": entry.deleted_at,
        "updated_at": entry.updated_at,
        "sync_seq": entry.sync_seq or 0,
    }


def habit_to_dict(habit: Habit, include_entries: bool = True) -> dict:
    visible_entries = (
        [entry_to_dict(e) for e in habit.entries if e.deleted_at is None]
        if include_entries
        else []
    )
    return {
        "id": habit.id,
        "name": habit.name,
        "description": habit.description,
        "icon": habit.icon,
        "color": habit.color,
        "tracking_type": habit.tracking_type,
        "habit_mode": habit.habit_mode,
        "target_value": habit.target_value,
        "unit": habit.unit,
        "frequency_type": habit.frequency_type,
        "frequency_target": habit.frequency_target,
        "frequency_days": parse_frequency_days(habit.frequency_days),
        "category": habit.category,
        "reminder_time": habit.reminder_time,
        "quit_started_at": habit.quit_started_at,
        "last_slip_at": habit.last_slip_at,
        "streak_shields": habit.streak_shields or 0,
        "last_shield_milestone": habit.last_shield_milestone or 0,
        "paused_until": habit.paused_until,
        "health_metric": habit.health_metric,
        "sort_order": habit.sort_order,
        "is_archived": habit.is_archived,
        "created_at": habit.created_at,
        "updated_at": habit.updated_at,
        "deleted_at": habit.deleted_at,
        "sync_seq": habit.sync_seq or 0,
        "entries": visible_entries,
    }


def _is_paused_on(habit: Habit, entry: HabitEntry | None, day: date) -> bool:
    if entry is not None and entry.deleted_at is None:
        if entry.entry_kind == "rest":
            return True
        if entry.entry_kind == "progress" and entry.value > 0:
            return False
    if habit.paused_until and len(habit.paused_until) == 10:
        try:
            until = date.fromisoformat(habit.paused_until)
            if habit.created_at.date() <= day <= until:
                return True
        except ValueError:
            pass
    return False


def _is_shielded_on(entry: HabitEntry | None) -> bool:
    return entry is not None and entry.deleted_at is None and entry.entry_kind == "shield"


def is_day_completed(habit: Habit, entry: HabitEntry | None, day: date, today: date) -> bool:
    if day > today:
        return False
    if entry is not None and entry.deleted_at is not None:
        entry = None

    if habit.habit_mode == "quit":
        anchor_dt = habit.quit_started_at or habit.created_at
        start_day = anchor_dt.date()
        if day < start_day:
            return False
        is_slip = entry is not None and (entry.entry_kind == "slip" or entry.value >= 1.0)
        if is_slip:
            return False
        if day < today:
            return not _is_paused_on(habit, entry, day)
        # Today requires explicit Verified Clean entry (`entry_kind == 'progress'` and `value < 1.0`)
        return entry is not None and entry.entry_kind == "progress" and entry.value < 1.0

    # Build mode
    if entry is None or entry.entry_kind != "progress":
        return False
    return entry.value >= habit.target_value


def is_day_scheduled(habit: Habit, day: date) -> bool:
    if habit.habit_mode == "quit" or habit.frequency_type != "specific_days":
        return True
    scheduled = set(parse_frequency_days(habit.frequency_days))
    return day.isoweekday() in scheduled


def _bridges_streak_on(habit: Habit, entry: HabitEntry | None, day: date) -> bool:
    if _is_shielded_on(entry) or _is_paused_on(habit, entry, day):
        return True
    if habit.habit_mode != "quit" and habit.frequency_type == "specific_days" and not is_day_scheduled(habit, day):
        return True
    return False


def compute_habit_stats(habit: Habit, today: date | None = None) -> dict:
    today = today or date.today()
    entry_map: dict[str, HabitEntry] = {
        e.date: e for e in habit.entries if e.deleted_at is None
    }

    earliest = (habit.quit_started_at or habit.created_at).date()
    for d_str in entry_map:
        try:
            parsed = date.fromisoformat(d_str)
            if parsed < earliest:
                earliest = parsed
        except ValueError:
            pass
    earliest = max(earliest, today - timedelta(days=364))

    current_streak = 0
    best_streak = 0
    total_completions = 0
    weekday_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    weekday_counts = {name: 0 for name in weekday_names}

    is_quit = habit.habit_mode == "quit"
    freq_type = habit.frequency_type

    cursor = earliest
    while cursor <= today:
        iso = cursor.isoformat()
        if is_day_completed(habit, entry_map.get(iso), cursor, today):
            total_completions += 1
            weekday_counts[weekday_names[cursor.weekday()]] += 1
        cursor += timedelta(days=1)

    if not is_quit and freq_type == "weekly":
        target = max(1, min(7, habit.frequency_target))
        first_week_start = earliest - timedelta(days=earliest.weekday())
        current_week_start = today - timedelta(days=today.weekday())

        running = 0
        ws = first_week_start
        while ws <= current_week_start:
            raw_end = ws + timedelta(days=6)
            we = min(raw_end, today)
            eff_start = max(ws, earliest)
            done = 0
            bridged = 0
            c = eff_start
            while c <= we:
                ent = entry_map.get(c.isoformat())
                if is_day_completed(habit, ent, c, today):
                    done += 1
                elif _is_shielded_on(ent) or _is_paused_on(habit, ent, c):
                    bridged += 1
                c += timedelta(days=1)
            days_avail = max(0, (we - eff_start).days + 1 - bridged)
            req = min(target, days_avail)
            if ws == current_week_start:
                best_streak = max(best_streak, running + done)
            elif done >= req:
                running += done
                best_streak = max(best_streak, running)
            else:
                best_streak = max(best_streak, done)
                running = 0
            ws += timedelta(days=7)

        c = max(current_week_start, earliest)
        while c <= today:
            if is_day_completed(habit, entry_map.get(c.isoformat()), c, today):
                current_streak += 1
            c += timedelta(days=1)

        ws = current_week_start - timedelta(days=7)
        while ws + timedelta(days=6) >= earliest:
            we = ws + timedelta(days=6)
            eff_start = max(ws, earliest)
            done = 0
            bridged = 0
            c = eff_start
            while c <= we:
                ent = entry_map.get(c.isoformat())
                if is_day_completed(habit, ent, c, today):
                    done += 1
                elif _is_shielded_on(ent) or _is_paused_on(habit, ent, c):
                    bridged += 1
                c += timedelta(days=1)
            days_avail = max(0, (we - eff_start).days + 1 - bridged)
            req = min(target, days_avail)
            if done >= req:
                current_streak += done
                ws -= timedelta(days=7)
            else:
                break
    else:
        running = 0
        cursor = earliest
        while cursor <= today:
            ent = entry_map.get(cursor.isoformat())
            completed = is_day_completed(habit, ent, cursor, today)
            if completed:
                running += 1
                if running > best_streak:
                    best_streak = running
            elif cursor == today and is_quit and not (ent is not None and (ent.entry_kind == "slip" or ent.value >= 1.0)):
                pass
            elif _bridges_streak_on(habit, ent, cursor):
                pass
            else:
                running = 0
            cursor += timedelta(days=1)

        if is_quit:
            today_ent = entry_map.get(today.isoformat())
            slipped_today = today_ent is not None and (
                today_ent.entry_kind == "slip" or today_ent.value >= 1.0
            )
            if not slipped_today:
                if is_day_completed(habit, today_ent, today, today):
                    current_streak += 1
                probe = today - timedelta(days=1)
                while probe >= earliest:
                    ent = entry_map.get(probe.isoformat())
                    if is_day_completed(habit, ent, probe, today):
                        current_streak += 1
                    elif _bridges_streak_on(habit, ent, probe):
                        pass
                    else:
                        break
                    probe -= timedelta(days=1)
        else:
            probe = today
            if not is_day_completed(habit, entry_map.get(today.isoformat()), today, today):
                probe = today - timedelta(days=1)
            while probe >= earliest:
                ent = entry_map.get(probe.isoformat())
                if is_day_completed(habit, ent, probe, today):
                    current_streak += 1
                elif not _bridges_streak_on(habit, ent, probe):
                    break
                probe -= timedelta(days=1)

    # Last 30 days completion rate (schedule & rest/shield aware)
    window_start = max(earliest, today - timedelta(days=29))
    window_done = 0
    scheduled_days = 0
    active_window_days = 0
    c = window_start
    while c <= today:
        ent = entry_map.get(c.isoformat())
        completed = is_day_completed(habit, ent, c, today)
        paused_or_shielded = _is_paused_on(habit, ent, c) or _is_shielded_on(ent)
        if completed:
            window_done += 1
        if not paused_or_shielded or completed:
            active_window_days += 1
            if is_day_scheduled(habit, c):
                scheduled_days += 1
        c += timedelta(days=1)

    if not is_quit and freq_type == "specific_days":
        denom = scheduled_days if scheduled_days > 0 else 1
        rate_30d = round(min(100.0, (window_done / denom) * 100.0), 1)
    elif not is_quit and freq_type == "weekly":
        expected = (max(active_window_days, 1) / 7.0) * max(1, min(7, habit.frequency_target))
        rate_30d = round(min(100.0, (window_done / expected) * 100.0), 1) if expected > 0 else 0.0
    else:
        denom = max(active_window_days, 1)
        rate_30d = round(min(100.0, (window_done / denom) * 100.0), 1)

    weekly_completions: list[dict] = []
    current_week_start = today - timedelta(days=today.weekday())
    for w in range(7, -1, -1):
        w_start = current_week_start - timedelta(weeks=w)
        w_end = min(w_start + timedelta(days=6), today)
        done = 0
        day_iter = w_start
        while day_iter <= w_end:
            if is_day_completed(habit, entry_map.get(day_iter.isoformat()), day_iter, today):
                done += 1
            day_iter += timedelta(days=1)
        weekly_completions.append(
            {
                "week_start": w_start.isoformat(),
                "completed": done,
            }
        )

    return {
        "habit_id": habit.id,
        "current_streak": current_streak,
        "best_streak": best_streak,
        "total_completions": total_completions,
        "completion_rate_30d": rate_30d,
        "weekday_counts": weekday_counts,
        "weekly_completions": weekly_completions,
    }


def compute_overview_stats(habits: list[Habit], today: date | None = None) -> dict:
    today = today or date.today()
    active = [h for h in habits if not h.is_archived and h.deleted_at is None]
    archived = [h for h in habits if h.is_archived and h.deleted_at is None]

    today_iso = today.isoformat()
    today_completed = 0
    overall_best_streak = 0
    total_checkins = 0

    for h in active:
        entry_map = {e.date: e for e in h.entries if e.deleted_at is None}
        if is_day_completed(h, entry_map.get(today_iso), today, today):
            today_completed += 1
        st = compute_habit_stats(h, today)
        if st["best_streak"] > overall_best_streak:
            overall_best_streak = st["best_streak"]
        total_checkins += st["total_completions"]

    today_total = len(active)
    today_rate = round((today_completed / today_total) * 100.0, 1) if today_total else 0.0

    last_7_days: list[dict] = []
    for offset in range(6, -1, -1):
        d = today - timedelta(days=offset)
        iso = d.isoformat()
        done_count = 0
        for h in active:
            entry_map = {e.date: e for e in h.entries if e.deleted_at is None}
            if is_day_completed(h, entry_map.get(iso), d, today):
                done_count += 1
        last_7_days.append(
            {
                "date": iso,
                "completed": done_count,
                "total": today_total,
            }
        )

    return {
        "active_habits": len(active),
        "archived_habits": len(archived),
        "today_completed": today_completed,
        "today_total": today_total,
        "today_rate": today_rate,
        "overall_best_streak": overall_best_streak,
        "total_checkins": total_checkins,
        "last_7_days": last_7_days,
    }
