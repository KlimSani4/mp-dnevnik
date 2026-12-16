"""Свои события в любой день, даже без пар. Тесты на настоящей PostgreSQL."""

import json
from collections.abc import AsyncIterator
from datetime import date, timedelta

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.core.models.base import Base
from src.core.models.group import Group, Student, StudentRole
from src.core.models.schedule import OverrideScope, OverrideType
from src.core.models.user import User
from src.core.services.schedule import ScheduleService
from src.shared.exceptions import ConflictError, ValidationError
from tests.conftest import TEST_DATABASE_URL

MONDAY = date(2026, 12, 14)
FREE_DAY = MONDAY + timedelta(days=3)  # четверг без пар
SUNDAY = MONDAY + timedelta(days=6)

ONLY_MONDAY = [
    {
        "weekday": 1,
        "pair_number": 1,
        "subject": "Математика",
        "start_time": "09:00",
        "end_time": "10:30",
        "lesson_type": "Лекция",
        "room": "ав1209",
        "date_from": "2026-09-01",
        "date_to": "2027-01-31",
    }
]


@pytest.fixture
async def maker() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    eng: AsyncEngine = create_async_engine(TEST_DATABASE_URL)
    try:
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except (OSError, SQLAlchemyError) as e:
        await eng.dispose()
        pytest.skip(f"PostgreSQL недоступна: {e}")
    yield async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await eng.dispose()


async def _setup(maker: async_sessionmaker[AsyncSession], *, schedule: bool = True) -> User:
    async with maker() as s:
        user = User(display_name="anna")
        s.add(user)
        await s.flush()
        group = Group(code="241-327", name="241-327", owner_id=user.id)
        s.add(group)
        await s.flush()
        s.add(Student(user_id=user.id, group_id=group.id, role=StudentRole.STUDENT, verified=True))
        await s.commit()
        if schedule:
            await ScheduleService(s).import_schedule("241-327", ONLY_MONDAY)
    return user


def _event(subject: str) -> str:
    return json.dumps({"subject": subject, "start_time": "18:00", "end_time": "19:00"})


@pytest.mark.parametrize("day", [FREE_DAY, SUNDAY])
async def test_own_event_on_day_without_lessons(
    maker: async_sessionmaker[AsyncSession], day: date
) -> None:
    user = await _setup(maker)
    async with maker() as s:
        await ScheduleService(s).create_override(
            None,
            group_code="241-327",
            scope=OverrideScope.PERSONAL,
            override_type=OverrideType.ADD,
            value=_event("Встретить маму"),
            target_date=day,
            author_id=user.id,
        )
    async with maker() as s:
        svc = ScheduleService(s)
        that_day = await svc.get_day_schedule("241-327", day, user_id=user.id, auto_import=False)
        week = await svc.get_week_schedule("241-327", day, user_id=user.id)
    assert [e.subject.name for e in that_day.entries] == ["Встретить маму"]
    # В неделе событие — в свой день, на понедельник не переезжает
    by_day = {d.schedule_date: [e.subject.name for e in d.entries] for d in week}
    if day.isoweekday() <= 6:
        assert by_day[day] == ["Встретить маму"]
    assert "Встретить маму" not in by_day[MONDAY]


async def test_group_event_on_free_day_is_seen_by_group(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    user = await _setup(maker)
    async with maker() as s:
        await ScheduleService(s).create_override(
            None,
            group_code="241-327",
            scope=OverrideScope.GROUP,
            override_type=OverrideType.ADD,
            value=_event("Сбор группы"),
            target_date=FREE_DAY,
            author_id=user.id,
        )
        day = await ScheduleService(s).get_day_schedule("241-327", FREE_DAY, auto_import=False)
    assert [e.subject.name for e in day.entries] == ["Сбор группы"]


async def test_without_entry_only_own_events_and_only_with_schedule(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    user = await _setup(maker, schedule=False)
    async with maker() as s:
        svc = ScheduleService(s)
        with pytest.raises(ConflictError):
            await svc.create_override(
                None,
                group_code="241-327",
                scope=OverrideScope.PERSONAL,
                override_type=OverrideType.ADD,
                value=_event("x"),
                target_date=FREE_DAY,
                author_id=user.id,
            )
        with pytest.raises(ValidationError):
            await svc.create_override(
                None,
                group_code="241-327",
                scope=OverrideScope.GROUP,
                override_type=OverrideType.CANCEL,
                target_date=FREE_DAY,
                author_id=user.id,
            )
