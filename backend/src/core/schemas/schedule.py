"""Schedule-related schemas."""

from __future__ import annotations

import uuid
from datetime import date, datetime, time
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.core.models.schedule import OverrideScope, OverrideType
from src.core.session import is_session_lesson


class SubjectBase(BaseModel):
    """Base subject schema."""

    name: str = Field(..., max_length=255)
    short_name: str | None = Field(None, max_length=64)


class SubjectCreate(BaseModel):
    """Subject creation schema (used for custom subjects)."""

    name: str = Field(..., max_length=255)


class SubjectCreateFull(SubjectBase):
    """Full subject creation schema (internal use)."""

    group_id: uuid.UUID | None = None
    is_custom: bool = False


class SubjectRequirementsUpdate(BaseModel):
    """Update assignment requirements for a subject (stored in group settings)."""

    total: int | None = Field(None, ge=0)
    type_breakdown: dict[str, int] | None = None


class SubjectResponse(SubjectBase):
    """Subject response schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    group_id: uuid.UUID | None
    is_custom: bool
    # Вариант по подгруппе → базовый предмет (#170); в выборе предмета не показываем
    parent_id: uuid.UUID | None = None


class ScheduleEntryBase(BaseModel):
    """Base schedule entry schema."""

    weekday: int = Field(..., ge=1, le=6)
    pair_number: int = Field(..., ge=1, le=7)
    start_time: time
    end_time: time
    location: str | None = Field(None, max_length=255)
    room: str | None = Field(None, max_length=64)
    teacher: str | None = Field(None, max_length=255)
    lesson_type: str | None = Field(None, max_length=64)


class ScheduleEntryCreate(ScheduleEntryBase):
    """Schedule entry creation schema."""

    group_id: uuid.UUID
    subject_id: uuid.UUID
    date_from: date | None = None
    date_to: date | None = None
    week_parity: str | None = Field(None, max_length=16)
    external_link: str | None = Field(None, max_length=512)
    raw_data: dict[str, Any] = Field(default_factory=dict)


class ScheduleEntryUpdate(BaseModel):
    """Schedule entry update schema."""

    location: str | None = None
    room: str | None = None
    external_link: str | None = None


class ScheduleChangeBrief(BaseModel):
    """Что изменилось в паре в этот день (#41): для отметки в расписании."""

    kind: str
    text: str = ""
    # «rasp.dmami.ru» или «Староста Иванов И.»
    source_label: str = ""
    before: dict[str, Any] = Field(default_factory=dict)
    after: dict[str, Any] = Field(default_factory=dict)


class ScheduleChangeResponse(ScheduleChangeBrief):
    """Изменение расписания группы (#41): для предупреждения на главной."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entry_id: uuid.UUID | None
    source: str
    author_name: str | None = None
    author_role: str | None = None
    lesson_date: date
    pair_number: int
    start_time: time
    subject: str
    created_at: datetime


class ScheduleEntryResponse(ScheduleEntryBase):
    """Schedule entry response schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    group_id: uuid.UUID
    subject_id: uuid.UUID
    date_from: date | None
    date_to: date | None
    week_parity: str | None
    external_link: str | None
    created_at: datetime
    updated_at: datetime
    # Занятие сессии (экзамен, консультация, зачёт) - для отдельной отметки в интерфейсе.
    is_session: bool = False
    # Староста отменил пару для группы: показываем зачёркнутой, а не прячем (#41)
    is_cancelled: bool = False
    # Изменение этой пары в этот день (#41)
    change: ScheduleChangeBrief | None = None

    @model_validator(mode="after")
    def _mark_session(self) -> Self:
        self.is_session = is_session_lesson(self.lesson_type)
        return self


class ScheduleEntryWithSubject(ScheduleEntryResponse):
    """Schedule entry with subject info."""

    subject: SubjectResponse


class OverrideBase(BaseModel):
    """Base override schema."""

    scope: OverrideScope
    override_type: OverrideType
    value: str | None = None
    target_date: date | None = None


class OverrideCreate(OverrideBase):
    """Override creation schema."""

    entry_id: uuid.UUID


class OverrideResponse(OverrideBase):
    """Override response schema."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    entry_id: uuid.UUID
    author_id: uuid.UUID
    student_id: uuid.UUID | None
    created_at: datetime


class DayScheduleResponse(BaseModel):
    """Day schedule response."""

    schedule_date: date
    weekday: int
    entries: list[ScheduleEntryWithSubject]
