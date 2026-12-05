"""«Только на переменах»: отложенная доставка уведомлений (#32)."""

import json
from datetime import datetime, time, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from src.core.services.breaks import hold_until
from src.gateways.telegram import delivery

MSK = timezone(timedelta(hours=3))
SPANS = [(time(9, 0), time(10, 30)), (time(10, 40), time(12, 10))]


def at(h: int, m: int) -> datetime:
    return datetime(2026, 12, 7, h, m, tzinfo=MSK)


def test_hold_until_end_of_current_lesson() -> None:
    assert hold_until(SPANS, at(9, 15)) == at(10, 30)
    assert hold_until(SPANS, at(10, 40)) == at(12, 10)


def test_break_and_after_lessons_send_now() -> None:
    assert hold_until(SPANS, at(10, 35)) is None
    assert hold_until(SPANS, at(12, 10)) is None
    assert hold_until([], at(9, 15)) is None


def test_deadline_before_break_sends_now() -> None:
    assert hold_until(SPANS, at(9, 15), deadline=at(10, 0)) is None
    assert hold_until(SPANS, at(9, 15), deadline=at(18, 0)) == at(10, 30)


@pytest.fixture
async def redis(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    from redis.asyncio import Redis

    from src.config import settings
    from src.shared import redis as shared

    r = Redis.from_url(settings.REDIS_URL, decode_responses=True)

    async def get_redis() -> Redis:
        return r

    monkeypatch.setattr(shared, "get_redis", get_redis)
    monkeypatch.setattr(delivery, "DEFERRED_KEY", "test:tg:deferred")
    await r.delete("test:tg:deferred")
    yield r
    await r.delete("test:tg:deferred")
    await r.aclose()


KB = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="Сдал", callback_data="d")]])
BREAKS = {"notify": {"breaks": True}}


async def test_setting_off_sends_during_lesson(redis) -> None:  # type: ignore[no-untyped-def]
    bot = AsyncMock()
    sent = await delivery.deliver(bot, 1, "t", KB, settings={}, spans=SPANS, now=at(9, 15))
    assert sent and bot.send_message.await_count == 1
    assert await redis.zcard("test:tg:deferred") == 0


async def test_deferred_until_break_then_flushed_once(redis) -> None:  # type: ignore[no-untyped-def]
    bot = AsyncMock()
    sent = await delivery.deliver(bot, 7, "срок", KB, settings=BREAKS, spans=SPANS, now=at(9, 15))
    assert not sent and bot.send_message.await_count == 0
    ((raw, score),) = await redis.zrange("test:tg:deferred", 0, -1, withscores=True)
    assert score == at(10, 30).timestamp() and json.loads(raw)["chat"] == 7

    assert await delivery.flush_deferred(bot, at(10, 29)) == 0
    assert await delivery.flush_deferred(bot, at(10, 30)) == 1
    assert await delivery.flush_deferred(bot, at(10, 31)) == 0
    args = bot.send_message.await_args
    assert args.args[:2] == (7, "срок")
    assert args.kwargs["reply_markup"].inline_keyboard[0][0].text == "Сдал"


@pytest.mark.usefixtures("redis")
async def test_during_break_sends_now_even_with_setting() -> None:
    bot = AsyncMock()
    assert await delivery.deliver(bot, 1, "t", None, settings=BREAKS, spans=SPANS, now=at(10, 35))
