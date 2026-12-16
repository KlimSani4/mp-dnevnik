"""Уведомления об изменении расписания (#41). Тесты на настоящей PostgreSQL."""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import date, time, timedelta
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

import src.core.services.schedule_changes as changes
from src.core.ics import build_ics, count_events
from src.core.models.base import Base
from src.core.models.group import Group, Student, StudentRole
from src.core.models.notification import Notification, NotificationPreference, NotificationType
from src.core.models.schedule import (
    OverrideScope,
    OverrideType,
    ScheduleChange,
    ScheduleChangeKind,
    ScheduleEntry,
)
from src.core.models.user import User
from src.core.services.schedule import ScheduleService
from tests.conftest import TEST_DATABASE_URL

TODAY = date.today()
# Ближайший рабочий день, начиная с послезавтра: пары в окне уведомлений
DAY = next(
    TODAY + timedelta(days=d) for d in range(2, 9) if (TODAY + timedelta(days=d)).isoweekday() <= 6
)
WD = DAY.isoweekday()
FAR = (TODAY + timedelta(days=60)).isoformat()


def item(subject: str, pair: int = 2, **extra: Any) -> dict[str, Any]:
    return {
        "weekday": extra.pop("weekday", WD),
        "pair_number": pair,
        "subject": subject,
        "start_time": "10:40",
        "end_time": "12:10",
        "lesson_type": "Лекция",
        "room": "ав1209",
        "teacher": "Иванов И.И.",
        "date_from": TODAY.isoformat(),
        "date_to": FAR,
        **extra,
    }


BASE = [item("Математика", 1), item("Физика", 2), item("История", 3)]


# ─── Сравнение без базы ───


def snap(subject: str, **kw: Any) -> dict[str, Any]:
    out = {
        "subject": subject,
        "weekday": WD,
        "pair_number": 2,
        "start_time": time(10, 40),
        "end_time": time(12, 10),
        "room": "ав1209",
        "location": None,
        "teacher": "Иванов",
        "lesson_type": "Лекция",
        "date_from": None,
        "date_to": None,
        "week_parity": None,
    }
    out.update(kw)
    return out


def test_diff_finds_room_change_removal_addition_and_move() -> None:
    a, b, c, d = (uuid.uuid4() for _ in range(4))
    other_wd = WD % 6 + 1
    old = {
        a: snap("Математика"),
        b: snap("Физика", pair_number=3),
        c: snap("История", pair_number=4),
    }
    new = {
        a: snap("Математика", room="ав5108"),  # сменили аудиторию
        d: snap("История", pair_number=1, weekday=other_wd),  # История переехала
    }
    drafts = changes.diff_import(old, new, TODAY)
    kinds = {x.subject: x.kind for x in drafts}
    assert kinds == {
        "Математика": ScheduleChangeKind.CHANGED,
        "Физика": ScheduleChangeKind.REMOVED,
        "История": ScheduleChangeKind.MOVED,
    }
    room = next(x for x in drafts if x.subject == "Математика")
    assert room.before == {"room": "ав1209"} and room.after == {"room": "ав5108"}
    assert "аудитория: ав1209 → ав5108" in changes.describe(room)
    assert "перенесена с" in changes.describe(next(x for x in drafts if x.subject == "История"))


def test_diff_ignores_lessons_outside_window() -> None:
    a = uuid.uuid4()
    later = TODAY + timedelta(days=changes.WINDOW_DAYS + 10)
    old = {a: snap("Математика", date_from=later)}
    new = {a: snap("Математика", date_from=later, room="ав5108")}
    assert changes.diff_import(old, new, TODAY) == []
    assert changes.diff_import(old, {}, TODAY) == []


def test_render_caps_long_lists() -> None:
    drafts = [
        changes.Draft(ScheduleChangeKind.CANCELLED, DAY, n, time(9), f"Предмет {n}")
        for n in range(1, 12)
    ]
    text = changes.render(drafts, html=True)
    assert text.startswith("<b>Изменения в расписании</b>")
    assert text.count("•") == changes.MAX_LINES + 1 and "и ещё 3" in text


# ─── На базе ───


@pytest.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(TEST_DATABASE_URL)
    try:
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except (OSError, SQLAlchemyError) as e:
        await eng.dispose()
        pytest.skip(f"PostgreSQL недоступна: {e}")
    yield eng
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await eng.dispose()


@dataclass
class World:
    maker: async_sessionmaker[AsyncSession]
    users: dict[str, User]
    sent: list[changes.Pending]


@pytest.fixture
async def world(engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch) -> World:
    maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    sent: list[changes.Pending] = []

    def capture(p: changes.Pending | None) -> None:
        if p:
            sent.append(p)

    monkeypatch.setattr(changes, "send_pending", capture)
    async with maker() as s:
        users = {n: User(display_name=n) for n in ("head", "anna", "boris", "pending")}
        s.add_all(users.values())
        await s.flush()
        group = Group(code="241-327", name="241-327", owner_id=users["head"].id)
        s.add(group)
        await s.flush()
        for n, u in users.items():
            s.add(
                Student(
                    user_id=u.id,
                    group_id=group.id,
                    role=StudentRole.STAROSTA if n == "head" else StudentRole.STUDENT,
                    verified=n != "pending",
                )
            )
        # Борис выключил уведомления об изменениях
        s.add(
            NotificationPreference(
                user_id=users["boris"].id, type=NotificationType.SCHEDULE_CHANGE, enabled=False
            )
        )
        await s.commit()
    return World(maker, users, sent)


async def _import(w: World, data: list[dict[str, Any]]) -> None:
    async with w.maker() as s:
        await ScheduleService(s).import_schedule("241-327", data)


async def _rows(w: World, model: Any) -> list[Any]:
    async with w.maker() as s:
        return list((await s.execute(select(model))).scalars())


async def test_first_import_is_not_a_change(world: World) -> None:
    await _import(world, BASE)
    assert await _rows(world, ScheduleChange) == []
    assert world.sent == []


async def test_rasp_changes_are_recorded_and_sent(world: World) -> None:
    w = world
    await _import(w, BASE)
    await _import(w, [item("Математика", 1, room="ав5108"), item("История", 3)])  # Физику убрали

    recorded = {c.subject: c.kind for c in await _rows(w, ScheduleChange)}
    assert recorded == {
        "Математика": ScheduleChangeKind.CHANGED,
        "Физика": ScheduleChangeKind.REMOVED,
    }
    # Сайт: всем подтверждённым, у кого включено; Telegram — тем же, одним сообщением
    told = {n.user_id for n in await _rows(w, Notification)}
    expected = {w.users[n].id for n in ("head", "anna")}
    assert told == expected
    assert len(w.sent) == 1 and set(w.sent[0].user_ids) == expected
    assert "Физика — пары больше нет в расписании" in w.sent[0].text

    # Повторная синхронизация без изменений — тишина
    await _import(w, [item("Математика", 1, room="ав5108"), item("История", 3)])
    assert len(w.sent) == 1


async def test_change_marks_lesson_in_schedule_and_feed(world: World) -> None:
    w = world
    await _import(w, BASE)
    await _import(w, [item("Математика", 1, room="ав5108"), *BASE[1:]])
    async with w.maker() as s:
        svc = ScheduleService(s)
        day = await svc.get_day_schedule("241-327", DAY, auto_import=False)
        week = await svc.get_week_schedule("241-327", DAY)
        feed = await svc.get_changes("241-327", 14)
    math = next(e for e in day.entries if e.subject.name == "Математика")
    assert math.change is not None and math.change.kind == "changed"
    assert "ав5108" in math.change.text
    week_day = next(d for d in week if d.schedule_date == DAY)
    assert next(e for e in week_day.entries if e.subject.name == "Математика").change is not None
    assert [c.subject for c in feed] == ["Математика"] and feed[0].text


async def test_starosta_cancel_notifies_group_and_stays_visible(world: World) -> None:
    w = world
    await _import(w, BASE)
    async with w.maker() as s:
        entry = (
            await s.execute(select(ScheduleEntry).where(ScheduleEntry.pair_number == 2))
        ).scalar_one()
        await ScheduleService(s).create_override(
            entry.id,
            scope=OverrideScope.GROUP,
            override_type=OverrideType.CANCEL,
            target_date=DAY,
            author_id=w.users["head"].id,
        )
    assert len(w.sent) == 1
    assert set(w.sent[0].user_ids) == {w.users["anna"].id}  # без старосты и выключившего
    assert "Физика — отменена" in w.sent[0].text

    async with w.maker() as s:
        svc = ScheduleService(s)
        day = await svc.get_day_schedule("241-327", DAY, auto_import=False)
        week = await svc.get_schedule_range("241-327", DAY, 1)
    physics = next(e for e in day.entries if e.subject.name == "Физика")
    assert physics.is_cancelled and physics.change and physics.change.kind == "cancelled"
    in_week = next(d for d in week if d.schedule_date == DAY)
    assert next(e for e in in_week.entries if e.subject.name == "Физика").is_cancelled
    # В календарь отменённая пара не попадает
    assert "Физика" not in build_ics("241-327", [in_week])
    assert count_events([in_week]) == len(in_week.entries) - 1


async def test_personal_override_is_silent(world: World) -> None:
    w = world
    await _import(w, BASE)
    async with w.maker() as s:
        entry = (await s.execute(select(ScheduleEntry).limit(1))).scalar_one()
        await ScheduleService(s).create_override(
            entry.id,
            scope=OverrideScope.PERSONAL,
            override_type=OverrideType.SKIP,
            target_date=DAY,
            author_id=w.users["anna"].id,
        )
    assert w.sent == [] and await _rows(w, ScheduleChange) == []


async def test_source_is_shown_in_message_feed_and_history(world: World) -> None:
    w = world
    await _import(w, BASE)
    await _import(w, [item("Математика", 1, room="ав5108"), *BASE[1:]])
    assert "Источник: rasp.dmami.ru" in w.sent[-1].text
    async with w.maker() as s:
        entry = (
            await s.execute(select(ScheduleEntry).where(ScheduleEntry.pair_number == 2))
        ).scalar_one()
        await ScheduleService(s).create_override(
            entry.id,
            scope=OverrideScope.GROUP,
            override_type=OverrideType.CANCEL,
            target_date=DAY,
            author_id=w.users["head"].id,
        )
    assert "Источник: Староста head" in w.sent[-1].text
    site = [n.message for n in await _rows(w, Notification)]
    assert any("Источник: Староста head" in m for m in site)

    async with w.maker() as s:
        history = await ScheduleService(s).get_history("241-327", w.users["anna"].id)
    assert [(h.subject, h.source_label) for h in history] == [
        ("Физика", "Староста head"),
        ("Математика", "rasp.dmami.ru"),
    ]
    assert history[0].author_role == "starosta"


async def test_history_is_for_group_members_only(world: World) -> None:
    from src.shared.exceptions import AuthorizationError

    async with world.maker() as s:
        stranger = User(display_name="stranger")
        s.add(stranger)
        await s.commit()
        with pytest.raises(AuthorizationError):
            await ScheduleService(s).get_history("241-327", stranger.id)


async def test_removing_group_cancel_tells_lesson_is_back(world: World) -> None:
    w = world
    await _import(w, BASE)
    async with w.maker() as s:
        entry = (
            await s.execute(select(ScheduleEntry).where(ScheduleEntry.pair_number == 2))
        ).scalar_one()
        override = await ScheduleService(s).create_override(
            entry.id,
            scope=OverrideScope.GROUP,
            override_type=OverrideType.CANCEL,
            target_date=DAY,
            author_id=w.users["head"].id,
        )
    async with w.maker() as s:
        await ScheduleService(s).delete_override(override.id, w.users["head"].id)
    assert "Физика — отмену сняли, пара будет" in w.sent[-1].text
    kinds = sorted(c.kind for c in await _rows(w, ScheduleChange))
    assert kinds == [ScheduleChangeKind.CANCELLED, ScheduleChangeKind.RESTORED]


async def test_notification_list_counts_unread(world: World) -> None:
    from src.core.services.notification import NotificationService

    w = world
    await _import(w, BASE)
    await _import(w, BASE[:2])
    async with w.maker() as s:
        listing = await NotificationService(s).get_user_notifications(w.users["anna"].id)
    assert listing.unread_count == 1 and listing.items[0].title == "Изменения в расписании"
