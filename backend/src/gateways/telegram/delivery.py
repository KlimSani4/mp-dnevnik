"""Доставка уведомлений с учётом «только на переменах» (#32).

Если у человека включено «только на переменах» и сейчас идёт пара его группы, сообщение
ложится в Redis (sorted set по времени отправки) и уходит задачей flush_deferred.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import date, datetime, time
from typing import Any

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.services import breaks
from src.core.services import notify_prefs as np
from src.gateways.telegram import rich

logger = logging.getLogger(__name__)

DEFERRED_KEY = "tg:deferred"


async def group_spans(
    session: AsyncSession, group_id: uuid.UUID, day: date
) -> list[tuple[time, time]]:
    """Пары группы в этот день: (начало, конец)."""
    from src.core.repositories.schedule import ScheduleEntryRepository

    entries = await ScheduleEntryRepository(session).get_day_schedule(group_id, day)
    return sorted({(e.start_time, e.end_time) for e in entries if e.start_time and e.end_time})


async def deliver(
    bot: Bot,
    chat_id: int,
    text: str,
    markup: InlineKeyboardMarkup | None,
    *,
    settings: dict[str, Any] | None,
    spans: list[tuple[time, time]],
    now: datetime,
    deadline: datetime | None = None,
    as_rich: bool = False,
) -> bool:
    """Отправить сейчас или отложить до конца пары. True — отправлено сейчас."""
    until = breaks.hold_until(spans, now, deadline) if np.breaks_only(settings) else None
    if until is not None:
        from src.shared.redis import get_redis

        item = {
            "id": uuid.uuid4().hex,
            "chat": chat_id,
            "text": text,
            "markup": markup.model_dump(mode="json", exclude_none=True) if markup else None,
            "rich": as_rich,
        }
        await (await get_redis()).zadd(DEFERRED_KEY, {json.dumps(item): until.timestamp()})
        return False
    await _send(bot, chat_id, text, markup, as_rich)
    return True


async def _send(
    bot: Bot, chat_id: int, text: str, markup: InlineKeyboardMarkup | None, as_rich: bool
) -> None:
    if as_rich:
        await rich.send(bot, chat_id, text, markup)
    else:
        await bot.send_message(chat_id, text, parse_mode="HTML", reply_markup=markup)


async def flush_deferred(bot: Bot, now: datetime) -> int:
    """Отправить всё, чьё время пришло. Возвращает число отправленных."""
    from src.shared.redis import get_redis

    redis = await get_redis()
    due = await redis.zrangebyscore(DEFERRED_KEY, "-inf", now.timestamp())
    sent = 0
    for raw in due:
        # ZREM — кто удалил, тот и отправляет: при нескольких подах сообщение уйдёт один раз
        if not await redis.zrem(DEFERRED_KEY, raw):
            continue
        item = json.loads(raw)
        markup = InlineKeyboardMarkup.model_validate(item["markup"]) if item["markup"] else None
        try:
            await _send(bot, int(item["chat"]), item["text"], markup, bool(item["rich"]))
            sent += 1
        except Exception as e:  # noqa: BLE001
            logger.warning("Deferred notification failed", extra={"error": str(e)})
    return sent
