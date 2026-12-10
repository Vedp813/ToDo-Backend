from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_uuid() -> str:
    return str(uuid.uuid4())


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_uuid)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="Habit Builder")
    password_hash: Mapped[str | None] = mapped_column(String(255), nullable=True)
    firebase_uid: Mapped[str | None] = mapped_column(String(128), unique=True, index=True, nullable=True)
    theme_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="dark")
    week_start_day: Mapped[int] = mapped_column(Integer, nullable=False, default=1)  # 1=Mon, 7=Sun
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    habits: Mapped[list["Habit"]] = relationship(
        "Habit", back_populates="user", cascade="all, delete-orphan"
    )


class Habit(Base):
    __tablename__ = "habits"

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str] = mapped_column(String(280), nullable=False, default="")
    icon: Mapped[str] = mapped_column(String(48), nullable=False, default="bolt")
    color: Mapped[str] = mapped_column(String(16), nullable=False, default="#7C5CFF")

    # 'boolean' | 'count' | 'measurement'
    tracking_type: Mapped[str] = mapped_column(String(24), nullable=False, default="boolean")
    # 'build' | 'quit'
    habit_mode: Mapped[str] = mapped_column(String(16), nullable=False, default="build")
    target_value: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    unit: Mapped[str] = mapped_column(String(32), nullable=False, default="")

    # 'daily' | 'weekly' | 'specific_days'
    frequency_type: Mapped[str] = mapped_column(String(24), nullable=False, default="daily")
    frequency_target: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    # Comma-separated ISO weekdays 1..7, e.g. "1,2,3,4,5,6,7"
    frequency_days: Mapped[str] = mapped_column(String(32), nullable=False, default="1,2,3,4,5,6,7")

    category: Mapped[str] = mapped_column(String(48), nullable=False, default="General")
    reminder_time: Mapped[str | None] = mapped_column(String(10), nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship("User", back_populates="habits")
    entries: Mapped[list["HabitEntry"]] = relationship(
        "HabitEntry", back_populates="habit", cascade="all, delete-orphan"
    )


class HabitEntry(Base):
    __tablename__ = "habit_entries"
    __table_args__ = (UniqueConstraint("habit_id", "date", name="uq_habit_entry_date"),)

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=new_uuid)
    habit_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("habits.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    # Local calendar date YYYY-MM-DD (timezone-safe across travel/devices)
    date: Mapped[str] = mapped_column(String(10), index=True, nullable=False)
    # For 'build' habits: progress amount (1.0 for boolean done, count/measurement value)
    # For 'quit' habits: 0.0 = clean, >= 1.0 = slip logged
    value: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    habit: Mapped["Habit"] = relationship("Habit", back_populates="entries")
