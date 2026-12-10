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


def habit_to_dict(habit: Habit, include_entries: bool = True) -> dict:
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
        "sort_order": habit.sort_order,
        "is_archived": habit.is_archived,
        "created_at": habit.created_at,
        "updated_at": habit.updated_at,
        "deleted_at": habit.deleted_at,
        "entries": habit.entries if include_entries else [],
    }


def is_day_completed(habit: Habit, entry: HabitEntry | None, day: date, today: date) -> bool:
    if day > today:
        return False
    if habit.habit_mode == "quit":
        start_day = habit.created_at.date()
        if day < start_day:
            return False
        # Clean unless a slip (value >= 1) is logged
        return entry is None or entry.value < 1.0
    # Build mode
    if entry is None:
        return False
    return entry.value >= habit.target_value


def compute_habit_stats(habit: Habit, today: date | None = None) -> dict:
    today = today or date.today()
    entry_map: dict[str, HabitEntry] = {e.date: e for e in habit.entries}

    # Determine date range to scan (up to 365 days or since earliest entry/created_at)
    earliest = habit.created_at.date()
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

    # Calculate best streak & total across window
    running = 0
    cursor = earliest
    while cursor <= today:
        iso = cursor.isoformat()
        completed = is_day_completed(habit, entry_map.get(iso), cursor, today)
        if completed:
            total_completions += 1
            weekday_counts[weekday_names[cursor.weekday()]] += 1
            running += 1
            if running > best_streak:
                best_streak = running
        else:
            running = 0
        cursor += timedelta(days=1)

    # Current streak: if today isn't completed yet (build mode), allow continuing from yesterday
    probe = today
    if not is_day_completed(habit, entry_map.get(today.isoformat()), today, today):
        if habit.habit_mode == "build":
            probe = today - timedelta(days=1)
        else:
            probe = today

    while probe >= earliest:
        if is_day_completed(habit, entry_map.get(probe.isoformat()), probe, today):
            current_streak += 1
            probe -= timedelta(days=1)
        else:
            break

    # Last 30 days completion rate
    window_start = max(earliest, today - timedelta(days=29))
    window_days = max((today - window_start).days + 1, 1)
    window_done = 0
    c = window_start
    while c <= today:
        if is_day_completed(habit, entry_map.get(c.isoformat()), c, today):
            window_done += 1
        c += timedelta(days=1)
    rate_30d = round((window_done / window_days) * 100.0, 1)

    # Last 8 weeks weekly completions
    weekly_completions: list[dict] = []
    # Align to Monday of current week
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
        entry_map = {e.date: e for e in h.entries}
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
            entry_map = {e.date: e for e in h.entries}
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
