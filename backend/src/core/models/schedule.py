"""Schedule-related models."""

import enum
import uuid
from datetime import date, datetime, time
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.models.base import Base, TimestampMixin, UUIDMixin

if TYPE_CHECKING:
    from src.core.models.assignment import Assignment
    from src.core.models.group import Group, Student
    from src.core.models.user import User


class Subject(Base, UUIDMixin):
    """Academic subject."""

    __tablename__ = "subjects"
    __table_args__ = (
        # Один предмет из официального расписания на группу (#139, миграция 006).
        # Личные предметы пользователей могут повторять название.
        Index(
            "uq_subjects_group_name_official",
            "group_id",
            "name",
            unique=True,
            postgresql_where=text("NOT is_custom AND group_id IS NOT NULL"),
        ),
    )

    name: Mapped[str] = mapped_column(String(255), nullable=False)
    short_name: Mapped[str | None] = mapped_column(String(64))
    group_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("groups.id"),
    )
    is_custom: Mapped[bool] = mapped_column(Boolean, default=False)
    # Владелец личного предмета (#101): такой предмет видит только он.
    # NULL — предмет из расписания или личный предмет, созданный до миграции 007.
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        index=True,
    )

    # В каких семестрах шёл предмет (#165): сквозные номера с первого курса,
    # проставляются при импорте расписания. NULL — по коду группы не понять.
    first_semester: Mapped[int | None] = mapped_column(Integer)
    last_semester: Mapped[int | None] = mapped_column(Integer)
    # Ссылка на таблицу с оценками (Google Sheets и т.п.), ставит ведущий (#165)
    grades_url: Mapped[str | None] = mapped_column(String(512))
    # Вариант по подгруппе («… 1 п/г») → базовый предмет (#170). В «Предметах»
    # показывается только базовый, в расписании — вариант, как в rasp.
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("subjects.id", ondelete="SET NULL"), index=True
    )

    # Relationships
    group: Mapped["Group | None"] = relationship("Group", back_populates="subjects")
    schedule_entries: Mapped[list["ScheduleEntry"]] = relationship(
        "ScheduleEntry",
        back_populates="subject",
    )
    assignments: Mapped[list["Assignment"]] = relationship(
        "Assignment",
        back_populates="subject",
    )


class ScheduleEntry(Base, UUIDMixin, TimestampMixin):
    """Single class in the schedule."""

    __tablename__ = "schedule_entries"

    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("groups.id", ondelete="CASCADE"),
        nullable=False,
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("subjects.id"),
        nullable=False,
    )
    weekday: Mapped[int] = mapped_column(Integer, nullable=False)  # 1-6 (Mon-Sat)
    pair_number: Mapped[int] = mapped_column(Integer, nullable=False)  # 1-7
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    end_time: Mapped[time] = mapped_column(Time, nullable=False)
    location: Mapped[str | None] = mapped_column(String(255))
    room: Mapped[str | None] = mapped_column(String(64))
    teacher: Mapped[str | None] = mapped_column(String(255))
    lesson_type: Mapped[str | None] = mapped_column(String(64))
    date_from: Mapped[date | None] = mapped_column(Date)
    date_to: Mapped[date | None] = mapped_column(Date)
    week_parity: Mapped[str | None] = mapped_column(String(16))  # odd/even/both
    external_link: Mapped[str | None] = mapped_column(String(512))
    raw_data: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")

    # Relationships
    group: Mapped["Group"] = relationship("Group", back_populates="schedule_entries")
    subject: Mapped["Subject"] = relationship("Subject", back_populates="schedule_entries")
    overrides: Mapped[list["ScheduleOverride"]] = relationship(
        "ScheduleOverride",
        back_populates="entry",
        cascade="all, delete-orphan",
    )


class OverrideScope(enum.StrEnum):
    """Scope of schedule override."""

    GROUP = "group"
    PERSONAL = "personal"


class OverrideType(enum.StrEnum):
    """Type of schedule override."""

    CANCEL = "cancel"
    ONLINE = "online"
    LINK = "link"
    ROOM = "room"
    NOTE = "note"
    SKIP = "skip"
    ADD = "add"  # Virtual event stored entirely in value JSON


class ScheduleOverride(Base, UUIDMixin, TimestampMixin):
    """Override for a schedule entry (cancelation, online mode, etc.)."""

    __tablename__ = "schedule_overrides"

    entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("schedule_entries.id", ondelete="CASCADE"),
        nullable=False,
    )
    scope: Mapped[OverrideScope] = mapped_column(
        Enum(OverrideScope, native_enum=False),
        nullable=False,
    )
    override_type: Mapped[OverrideType] = mapped_column(
        Enum(OverrideType, native_enum=False),
        nullable=False,
    )
    value: Mapped[str | None] = mapped_column(Text)
    date: Mapped[date | None] = mapped_column(Date)  # null = all dates
    author_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id"),
        nullable=False,
    )
    student_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("students.id"),
    )

    # Relationships
    entry: Mapped["ScheduleEntry"] = relationship("ScheduleEntry", back_populates="overrides")
    author: Mapped["User"] = relationship(
        "User",
        back_populates="schedule_overrides",
        foreign_keys=[author_id],
    )
    student: Mapped["Student | None"] = relationship(
        "Student",
        back_populates="schedule_overrides",
    )


class ScheduleChangeKind(enum.StrEnum):
    """Что произошло с парой (#41)."""

    ADDED = "added"  # новая пара
    REMOVED = "removed"  # пару убрали из расписания вуза
    CANCELLED = "cancelled"  # староста отменил пару
    MOVED = "moved"  # перенесли на другой день или пару
    CHANGED = "changed"  # другое время, аудитория, преподаватель или формат
    RESTORED = "restored"  # отмену сняли — пара будет


class ScheduleChange(Base, UUIDMixin):
    """Изменение расписания группы, о котором сообщили студентам (#41).

    Пишется при синхронизации с rasp.dmami.ru и при изменениях старосты. По нему
    сайт показывает предупреждение на главной и отметку на паре в расписании.
    """

    __tablename__ = "schedule_changes"
    __table_args__ = (Index("ix_schedule_changes_group_date", "group_id", "lesson_date"),)

    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("groups.id", ondelete="CASCADE"),
        nullable=False,
    )
    # Без внешнего ключа: удалённая пара остаётся в истории изменений
    entry_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    kind: Mapped[ScheduleChangeKind] = mapped_column(
        Enum(ScheduleChangeKind, native_enum=False, length=16), nullable=False
    )
    # rasp — синхронизация с rasp.dmami.ru; group — изменение участника группы (автор ниже)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Имя и роль на момент изменения: история не меняется, если человек сменит роль
    author_name: Mapped[str | None] = mapped_column(String(255))
    author_role: Mapped[str | None] = mapped_column(String(32))
    lesson_date: Mapped[date] = mapped_column(Date, nullable=False)
    pair_number: Mapped[int] = mapped_column(Integer, nullable=False)
    start_time: Mapped[time] = mapped_column(Time, nullable=False)
    subject: Mapped[str] = mapped_column(String(255), nullable=False)
    before: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    after: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
