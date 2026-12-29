from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


TrackingType = Literal["boolean", "count", "measurement"]
HabitMode = Literal["build", "quit"]
FrequencyType = Literal["daily", "weekly", "specific_days"]
EntryKind = Literal["progress", "shield", "rest", "slip"]


# ── Auth Schemas ──────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    name: str = Field(default="Habit Builder", min_length=1, max_length=120)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str


class FirebaseLoginRequest(BaseModel):
    id_token: str


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ForgotPasswordResponse(BaseModel):
    status: str = "ok"
    message: str
    reset_token: str | None = None


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    reset_token: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=6, max_length=128)


class DeleteAccountResponse(BaseModel):
    status: str = "deleted"


class UserUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    theme_mode: Literal["dark", "light", "system"] | None = None
    week_start_day: int | None = Field(default=None, ge=1, le=7)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    name: str
    theme_mode: str
    week_start_day: int
    created_at: datetime


class AuthResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserOut


# ── Habit & Entry Schemas ─────────────────────────────────────────────────────

class HabitEntryUpsert(BaseModel):
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    value: float = Field(ge=0.0)
    entry_kind: EntryKind = "progress"
    trigger_tag: str | None = Field(default=None, max_length=32)
    note: str | None = Field(default=None, max_length=2000)


class HabitEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    habit_id: str
    date: str
    value: float
    entry_kind: str = "progress"
    trigger_tag: str | None = None
    note: str | None = None
    deleted_at: datetime | None = None
    updated_at: datetime
    sync_seq: int = 0


class HabitBase(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=280)
    icon: str = Field(default="bolt", max_length=48)
    color: str = Field(default="#8B5CF6", pattern=r"^#[0-9A-Fa-f]{6}$")
    tracking_type: TrackingType = "boolean"
    habit_mode: HabitMode = "build"
    target_value: float = Field(default=1.0, gt=0.0)
    unit: str = Field(default="", max_length=32)
    frequency_type: FrequencyType = "daily"
    frequency_target: int = Field(default=7, ge=1, le=31)
    frequency_days: list[int] = Field(default_factory=lambda: [1, 2, 3, 4, 5, 6, 7])
    category: str = Field(default="General", max_length=48)
    reminder_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    quit_started_at: datetime | None = None
    last_slip_at: datetime | None = None
    streak_shields: int = Field(default=0, ge=0, le=3)
    last_shield_milestone: int = Field(default=0, ge=0)
    paused_until: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    health_metric: str | None = Field(default=None, max_length=48)
    sort_order: int = 0
    is_archived: bool = False

    @field_validator("frequency_days")
    @classmethod
    def validate_days(cls, v: list[int]) -> list[int]:
        cleaned = sorted({d for d in v if 1 <= d <= 7})
        return cleaned or [1, 2, 3, 4, 5, 6, 7]


class HabitCreate(HabitBase):
    id: str | None = Field(default=None, max_length=64)


class HabitUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=280)
    icon: str | None = Field(default=None, max_length=48)
    color: str | None = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    tracking_type: TrackingType | None = None
    habit_mode: HabitMode | None = None
    target_value: float | None = Field(default=None, gt=0.0)
    unit: str | None = Field(default=None, max_length=32)
    frequency_type: FrequencyType | None = None
    frequency_target: int | None = Field(default=None, ge=1, le=31)
    frequency_days: list[int] | None = None
    category: str | None = Field(default=None, max_length=48)
    reminder_time: str | None = Field(default=None, pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    quit_started_at: datetime | None = None
    last_slip_at: datetime | None = None
    streak_shields: int | None = Field(default=None, ge=0, le=3)
    last_shield_milestone: int | None = Field(default=None, ge=0)
    paused_until: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    health_metric: str | None = Field(default=None, max_length=48)
    sort_order: int | None = None
    is_archived: bool | None = None


class HabitOut(HabitBase):
    id: str
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None
    sync_seq: int = 0
    entries: list[HabitEntryOut] = Field(default_factory=list)


class ReorderRequest(BaseModel):
    ordered_ids: list[str]


# ── HLC Delta Sync Schemas ────────────────────────────────────────────────────

class SyncEntryPayload(BaseModel):
    id: str | None = None
    habit_id: str
    date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    value: float = Field(ge=0.0)
    entry_kind: EntryKind = "progress"
    trigger_tag: str | None = Field(default=None, max_length=32)
    note: str | None = Field(default=None, max_length=2000)
    deleted_at: datetime | None = None
    updated_at: datetime

    @field_validator("note", mode="before")
    @classmethod
    def truncate_note(cls, v: str | None) -> str | None:
        if isinstance(v, str) and len(v) > 2000:
            return v[:2000]
        return v


class SyncHabitPayload(HabitBase):
    id: str = Field(min_length=1, max_length=64)
    created_at: datetime
    updated_at: datetime
    deleted_at: datetime | None = None

    @field_validator("name", mode="before")
    @classmethod
    def truncate_name(cls, v: str) -> str:
        return v[:120] if isinstance(v, str) and len(v) > 120 else v

    @field_validator("description", mode="before")
    @classmethod
    def truncate_desc(cls, v: str) -> str:
        return v[:280] if isinstance(v, str) and len(v) > 280 else v


class SyncRequest(BaseModel):
    cursor: str | None = None
    habits: list[SyncHabitPayload] = Field(default_factory=list)
    entries: list[SyncEntryPayload] = Field(default_factory=list)
    upserted_habits: list[SyncHabitPayload] = Field(default_factory=list)
    upserted_entries: list[SyncEntryPayload] = Field(default_factory=list)
    deleted_ids: list[str] = Field(default_factory=list)
    last_synced_at: datetime | None = None


class SyncResponse(BaseModel):
    server_time: datetime
    next_cursor: str
    has_more: bool = False
    habits: list[HabitOut] = Field(default_factory=list)
    entries: list[HabitEntryOut] = Field(default_factory=list)
    merged_habits_count: int
    merged_entries_count: int


# ── Stats Schemas ─────────────────────────────────────────────────────────────

class HabitStatsOut(BaseModel):
    habit_id: str
    current_streak: int
    best_streak: int
    total_completions: int
    completion_rate_30d: float
    weekday_counts: dict[str, int]
    weekly_completions: list[dict]


class OverviewStatsOut(BaseModel):
    active_habits: int
    archived_habits: int
    today_completed: int
    today_total: int
    today_rate: float
    overall_best_streak: int
    total_checkins: int
    last_7_days: list[dict]
