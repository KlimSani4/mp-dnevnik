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
    assert "<b>Сводка</b> · выключена" in done
    await u.send("/start")
    assert "Настроить уведомления" not in " ".join(u.last().buttons())


async def test_screens_are_cards_that_change_in_place(sim: BotSim) -> None:
    """/start — картинка с подписью; переходы меняют картинку и подпись в том же сообщении."""
    u = sim.user(1003, "Вера")
    await u.send("/start")
    home = u.last()
    home_id, home_photo = home.id, home.photo
    assert home_photo and "Укажите группу" in home.text

    await u.press("Как это работает")
    guide = u.last()
    assert guide.id == home_id, "экран меняется на месте, а не новым сообщением"
    assert guide.photo != home_photo and "Как работает Nexora" in guide.text

    cover = guide.photo
    await u.press("Расписание")
    assert u.last().id == home_id and u.last().photo == cover  # тот же раздел — та же обложка
    assert "<b>Расписание</b>" in u.last().text
