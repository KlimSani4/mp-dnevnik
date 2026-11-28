# ruff: noqa: ARG002 — сигнатуры BaseSession, аргументы заглушке не нужны
"""Симулятор Telegram для сценарных проверок бота: настоящий Dispatcher, ненастоящая сеть.

Сессия aiogram подменена: вызовы Bot API не уходят в Telegram, а складываются в «чат»
пользователя, где сообщения редактируются на месте, как в клиенте. Так можно пройти
сценарий целиком — /start, кнопки, мастер — и посмотреть, что человек увидел бы.

    sim = BotSim()
    u = sim.user(1001, "Аня")
    await u.send("/start")
    await u.press("Настроить уведомления")
    print(u.screen())
"""

from __future__ import annotations

import hashlib
import itertools
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageCaption,
    EditMessageMedia,
    EditMessageReplyMarkup,
    EditMessageText,
    GetMe,
    SendMessage,
    SendPhoto,
    TelegramMethod,
)
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    Chat,
    InlineKeyboardMarkup,
    Message,
    PhotoSize,
    Update,
    User,
)

BOT_USER = User(id=42, is_bot=True, first_name="Nexora", username="nexora_test_bot")

_DISPATCHER: Dispatcher | None = None


def _dispatcher() -> Dispatcher:
    """Роутеры — синглтоны модулей, их можно подключить только к одному диспетчеру."""
    global _DISPATCHER
    if _DISPATCHER is None:
        from src.gateways.telegram.bot import create_dispatcher

        _DISPATCHER = create_dispatcher()
    return _DISPATCHER


@dataclass
class Shown:
    id: int
    text: str  # у фото — подпись
    markup: InlineKeyboardMarkup | None
    edits: int = 0
    photo: str | None = None  # file_id картинки; одинаковые картинки — одинаковый id

    def buttons(self) -> list[str]:
        if not self.markup:
            return []
        return [b.text for row in self.markup.inline_keyboard for b in row]

    def render(self) -> str:
        out = f"[картинка {self.photo}]\n{self.text}" if self.photo else self.text
        if self.markup:
            rows = [" | ".join(f"[{b.text}]" for b in row) for row in self.markup.inline_keyboard]
            out += "\n" + "\n".join(rows)
        return out


@dataclass
class ChatLog:
    messages: dict[int, Shown] = field(default_factory=dict)
    alerts: list[tuple[str, bool]] = field(default_factory=list)  # (текст, show_alert)


class FakeSession(BaseSession):
    def __init__(self, sim: BotSim) -> None:
        super().__init__()
        self.sim = sim

    async def close(self) -> None:
        return None

    async def stream_content(
        self,
        url: str,
        headers: dict[str, Any] | None = None,
        timeout: int = 30,
        chunk_size: int = 65536,
        raise_for_status: bool = True,
    ) -> AsyncGenerator[bytes, None]:
        if False:
            yield b""

    async def make_request(
        self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None
    ) -> Any:
        self.sim.calls.append(method)
        if isinstance(method, GetMe):
            return BOT_USER
        if isinstance(method, SendMessage):
            chat = self.sim.chat(int(method.chat_id))
            mid = next(self.sim.ids)
            markup = (
                method.reply_markup
                if isinstance(method.reply_markup, InlineKeyboardMarkup)
                else None
            )
            chat.messages[mid] = Shown(mid, method.text, markup)
            return self.sim.message(int(method.chat_id), mid, method.text, markup)
        if isinstance(method, SendPhoto):
            chat = self.sim.chat(int(method.chat_id))
            mid = next(self.sim.ids)
            markup = (
                method.reply_markup
                if isinstance(method.reply_markup, InlineKeyboardMarkup)
                else None
            )
            shown = Shown(mid, method.caption or "", markup, photo=_file_id(method.photo))
            chat.messages[mid] = shown
            return self.sim.shown_message(int(method.chat_id), shown)
        if isinstance(method, EditMessageMedia):
            chat = self.sim.chat(int(method.chat_id or 0))
            shown = chat.messages[int(method.message_id or 0)]
            shown.photo = _file_id(method.media.media)
            shown.text = method.media.caption or ""
            shown.markup, shown.edits = method.reply_markup, shown.edits + 1
            return self.sim.shown_message(int(method.chat_id or 0), shown)
        if isinstance(method, EditMessageCaption):
            chat = self.sim.chat(int(method.chat_id or 0))
            shown = chat.messages[int(method.message_id or 0)]
            shown.text = method.caption or ""
            shown.markup, shown.edits = method.reply_markup, shown.edits + 1
            return self.sim.shown_message(int(method.chat_id or 0), shown)
        if isinstance(method, EditMessageText):
            chat = self.sim.chat(int(method.chat_id or 0))
            shown = chat.messages[int(method.message_id or 0)]
            shown.text, shown.markup, shown.edits = (
                method.text,
                method.reply_markup,
                shown.edits + 1,
            )
            return self.sim.message(int(method.chat_id or 0), shown.id, shown.text, shown.markup)
        if isinstance(method, EditMessageReplyMarkup):
            chat = self.sim.chat(int(method.chat_id or 0))
            shown = chat.messages[int(method.message_id or 0)]
            shown.markup, shown.edits = method.reply_markup, shown.edits + 1
            return True
        if isinstance(method, AnswerCallbackQuery):
            if method.text:
                self.sim.last_user_chat().alerts.append((method.text, bool(method.show_alert)))
            return True
        return True


def _file_id(photo: Any) -> str:
    if isinstance(photo, BufferedInputFile):
        return "img-" + hashlib.sha1(photo.data).hexdigest()[:10]
    return str(photo)


class BotSim:
    def __init__(self) -> None:
        self.calls: list[TelegramMethod[Any]] = []
        self.ids = itertools.count(1)
        self.update_ids = itertools.count(1)
        self.chats: dict[int, ChatLog] = {}
        self._last_chat = 0
        self.bot = Bot(
            "42:SIMULATED",
            session=FakeSession(self),
            default=DefaultBotProperties(parse_mode="HTML"),
        )
        self.dp = _dispatcher()

    def chat(self, chat_id: int) -> ChatLog:
        return self.chats.setdefault(chat_id, ChatLog())

    def last_user_chat(self) -> ChatLog:
        return self.chat(self._last_chat)

    def message(
        self, chat_id: int, mid: int, text: str, markup: InlineKeyboardMarkup | None
    ) -> Message:
        return Message(
            message_id=mid,
            date=datetime.now(tz=UTC),
            chat=Chat(id=chat_id, type="private"),
            from_user=BOT_USER,
            text=text,
            reply_markup=markup,
        ).as_(self.bot)

    def shown_message(self, chat_id: int, shown: Shown) -> Message:
        if not shown.photo:
            return self.message(chat_id, shown.id, shown.text, shown.markup)
        return Message(
            message_id=shown.id,
            date=datetime.now(tz=UTC),
            chat=Chat(id=chat_id, type="private"),
            from_user=BOT_USER,
            caption=shown.text,
            photo=[
                PhotoSize(file_id=shown.photo, file_unique_id=shown.photo, width=1280, height=520)
            ],
            reply_markup=shown.markup,
        ).as_(self.bot)

    def user(self, tg_id: int, first_name: str, username: str | None = None) -> SimUser:
        return SimUser(self, User(id=tg_id, is_bot=False, first_name=first_name, username=username))

    async def feed(self, update: Update, chat_id: int) -> None:
        self._last_chat = chat_id
        await self.dp.feed_update(self.bot, update)


class SimUser:
    def __init__(self, sim: BotSim, tg: User) -> None:
        self.sim, self.tg = sim, tg

    @property
    def log(self) -> ChatLog:
        return self.sim.chat(self.tg.id)

    def last(self) -> Shown:
        return self.log.messages[max(self.log.messages)]

    async def send(self, text: str) -> None:
        mid = next(self.sim.ids)
        msg = Message(
            message_id=mid,
            date=datetime.now(tz=UTC),
            chat=Chat(id=self.tg.id, type="private"),
            from_user=self.tg,
            text=text,
        )
        await self.sim.feed(Update(update_id=next(self.sim.update_ids), message=msg), self.tg.id)

    async def press(self, label: str, message: Shown | None = None) -> None:
        """Нажать кнопку по тексту (подстрока) в сообщении; по умолчанию — в последнем с кнопками."""
        if message is None:
            with_buttons = [m for m in self.log.messages.values() if m.markup]
            if not with_buttons:
                raise AssertionError("нет сообщений с кнопками")
            message = max(with_buttons, key=lambda m: m.id)
        assert message.markup is not None
        button = next(
            (b for row in message.markup.inline_keyboard for b in row if label in b.text), None
        )
        if button is None:
            raise AssertionError(f"нет кнопки «{label}» в: {message.buttons()}")
        if button.callback_data is None:
            raise AssertionError(f"«{button.text}» — не callback-кнопка (url={button.url})")
        query = CallbackQuery(
            id=str(next(self.sim.ids)),
            from_user=self.tg,
            chat_instance="sim",
            message=self.sim.shown_message(self.tg.id, message),
            data=button.callback_data,
        )
        await self.sim.feed(
            Update(update_id=next(self.sim.update_ids), callback_query=query), self.tg.id
        )

    def screen(self) -> str:
        """Весь чат глазами пользователя: сообщения в порядке появления, всплывающие ответы."""
        parts = [m.render() for _, m in sorted(self.log.messages.items())]
        parts += [f"(всплывашка{' alert' if alert else ''}: {t})" for t, alert in self.log.alerts]
        return "\n\n---\n".join(parts)
