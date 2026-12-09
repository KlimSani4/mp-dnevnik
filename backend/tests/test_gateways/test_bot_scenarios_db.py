"""Сценарии бота целиком через Dispatcher и симулятор Telegram (#32). Нужна PostgreSQL."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.core.models.base import Base
from src.gateways.telegram.handlers import callbacks, notify, settings, start
from tests.bot_sim import BotSim
from tests.conftest import TEST_DATABASE_URL

RASP = {"241-327"}


@pytest.fixture
async def sim(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[BotSim]:
    from src.integrations import rasp_groups

    eng: AsyncEngine = create_async_engine(TEST_DATABASE_URL)
    try:
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except (OSError, SQLAlchemyError) as e:
        await eng.dispose()
        pytest.skip(f"PostgreSQL недоступна: {e}")
    mk = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)

    @asynccontextmanager
    async def session() -> AsyncIterator[AsyncSession]:
        async with mk() as s:
            yield s

    async def groups() -> dict[str, str]:
        return {rasp_groups.normalize(c): c for c in RASP}

    async def no_schedule(_code: str) -> list[object]:
        return []

    for mod in (callbacks, settings, notify, start):
        monkeypatch.setattr(mod, "get_session", session)
    monkeypatch.setattr(rasp_groups, "rasp_groups", groups)
    monkeypatch.setattr("src.integrations.rasp_parser.fetch_group_schedule", no_schedule)
    yield BotSim()
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await eng.dispose()


async def test_join_message_survives_wizard(sim: BotSim) -> None:
    """Ответ на ввод группы остаётся в чате, мастер приходит отдельным сообщением."""
    u = sim.user(1001, "Аня")
    await u.send("/start")
    await u.press("Указать группу")
    await u.send("241-327")
    joined = u.last()
    assert "241-327" in joined.text
    await u.press("Настроить уведомления")
    assert "241-327" in u.log.messages[joined.id].text
    assert "Настроить уведомления" not in " ".join(u.log.messages[joined.id].buttons())
    assert "Что присылать" in u.last().text


async def test_wizard_quiet_path_is_two_steps(sim: BotSim) -> None:
    u = sim.user(1002, "Боря")
    await u.send("/start")
    await u.send("/notify")  # мастер ещё не пройден — /notify открывает его
    assert "Что присылать" in u.last().text
    await u.press("Только важное")
    assert "Шаг 2 из 2" in u.last().text
    await u.press("23:00")
    done = u.last().text
    assert "Уведомления настроены" in done
    assert "<td>выключена</td>" in done.split("Сводка", 1)[1][:40]
    await u.send("/start")
    assert "Настроить уведомления" not in " ".join(u.last().buttons())


async def _student_with_assignment(sim: BotSim, tg_id: int) -> str:
    from sqlalchemy import select

    from src.core.models.assignment import Assignment
    from src.core.models.group import Group, Student
    from src.core.models.schedule import Subject

    u = sim.user(tg_id, "Вера")
    await u.send("/start")
    await u.press("Указать группу")
    await u.send("241-327")
    async with notify.get_session() as s:
        student = (await s.execute(select(Student))).scalars().one()
        student.verified = True
        group = await s.get(Group, student.group_id)
        assert group is not None
        subject = Subject(name="Сети ЭВМ", group_id=group.id, is_custom=False)
        s.add(subject)
        await s.flush()
        a = Assignment(
            group_id=group.id, subject_id=subject.id, title="ЛР 3", author_id=student.user_id
        )
        s.add(a)
        await s.commit()
        return a.id.hex


async def test_deadline_buttons_done_undone_forget(sim: BotSim) -> None:
    from sqlalchemy import select

    from src.core.models.assignment import TaskState, TaskStatus

    hex_id = await _student_with_assignment(sim, 1003)
    u = sim.user(1003, "Вера")
    kb = notify.deadline_keyboard(hex_id)
    await sim.bot.send_message(1003, "ЛР 3 — до завтра", reply_markup=kb)
    reminder = u.last()
    assert reminder.buttons() == ["Сдал", "Открыть на сайте", "Не напоминать об этом задании"]

    await u.press("Сдал")
    assert "На проверке" in reminder.text and reminder.buttons() == ["Снять отметку"]
    async with notify.get_session() as s:
        assert await s.scalar(select(TaskStatus.state)) == TaskState.REVIEW

    await u.press("Снять отметку")
    # симулятор не хранит entities, поэтому сверяем без разметки
    assert "На проверке" not in reminder.text and "Сдал" in reminder.buttons()
    async with notify.get_session() as s:
        assert await s.scalar(select(TaskStatus.state)) == TaskState.TODO

    await u.press("Не напоминать")
    assert "больше не напомню" in reminder.text and reminder.buttons() == ["Вернуть"]
    prefs = await notify.load_prefs(1003)
    assert prefs is not None and prefs.settings["notify"]["muted"] == [hex_id]
    await u.press("Вернуть")
    prefs = await notify.load_prefs(1003)
    assert prefs is not None and prefs.settings["notify"]["muted"] == []


async def test_returning_start_points_to_site(sim: BotSim) -> None:
    await _student_with_assignment(sim, 1004)
    u = sim.user(1004, "Вера")
    await u.send("/start")
    screen = u.last()
    assert "241-327" in screen.text and "Присылаю" in screen.text
    assert {"Открыть Nexora", "Уведомления"} <= set(screen.buttons())
    await u.press("Уведомления")
    labels = " ".join(u.last().buttons())
    assert "Только на переменах" in labels and "Очередь открыта" in labels
    await u.press("Только на переменах")
    prefs = await notify.load_prefs(1004)
    assert prefs is not None and prefs.breaks
