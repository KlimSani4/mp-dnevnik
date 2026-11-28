"""Экран бота = картинка + подпись + кнопки, который меняется на месте.

Обложка раздела загружается в Telegram один раз: дальше шлём её file_id. Картинку дня
(расписание, сводка) рисуем каждый раз заново. Подпись длиннее лимита Telegram уходит
обычным текстом — содержание важнее картинки.
"""

from __future__ import annotations

import html
import logging
import re

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
)

from src.gateways.telegram import cards

logger = logging.getLogger(__name__)

CAPTION_LIMIT = 1024

# обложка → (file_id, file_unique_id) после первой загрузки
_uploaded: dict[str, tuple[str, str]] = {}


def _photo(cover: str | None, image: bytes | None) -> str | BufferedInputFile:
    if image is not None:
        return BufferedInputFile(image, "card.png")
    assert cover is not None
    if cover in _uploaded:
        return _uploaded[cover][0]
    return BufferedInputFile(cards.cover(cover), f"{cover}.png")


def _remember(cover: str | None, msg: Message | bool) -> None:
    if cover and cover not in _uploaded and isinstance(msg, Message) and msg.photo:
        _uploaded[cover] = (msg.photo[-1].file_id, msg.photo[-1].file_unique_id)


def _fits(text: str) -> bool:
    """Лимит подписи — по видимому тексту, без HTML-тегов."""
    return len(html.unescape(re.sub(r"<[^>]+>", "", text))) <= CAPTION_LIMIT


async def send(
    bot: Bot,
    chat_id: int,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    *,
    cover: str | None = None,
    image: bytes | None = None,
    **kwargs: object,
) -> Message:
    if (cover is None and image is None) or not _fits(text):
        return await bot.send_message(chat_id, text, reply_markup=reply_markup, **kwargs)  # type: ignore[arg-type]
    msg = await bot.send_photo(
        chat_id,
        _photo(cover, image),
        caption=text,
        reply_markup=reply_markup,
        **kwargs,  # type: ignore[arg-type]
    )
    _remember(cover, msg)
    return msg


async def answer(
    message: Message,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    *,
    cover: str | None = None,
    image: bytes | None = None,
) -> Message:
    assert message.bot is not None
    return await send(message.bot, message.chat.id, text, reply_markup, cover=cover, image=image)


async def show(
    callback: CallbackQuery,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    *,
    cover: str | None = None,
    image: bytes | None = None,
) -> None:
    """Показать экран в сообщении с кнопкой; не вышло — прислать новым сообщением."""
    msg = callback.message
    try:
        if isinstance(msg, Message) and msg.photo and _fits(text) and (cover or image):
            same = (
                image is None
                and cover in _uploaded
                and msg.photo[-1].file_unique_id == _uploaded[cover][1]
            )
            if same:
                await msg.edit_caption(caption=text, reply_markup=reply_markup)
            else:
                media = InputMediaPhoto(media=_photo(cover, image), caption=text, parse_mode="HTML")
                _remember(cover, await msg.edit_media(media=media, reply_markup=reply_markup))
            return
        if isinstance(msg, Message) and msg.text:
            await msg.edit_text(text, reply_markup=reply_markup)
            return
    except TelegramBadRequest as e:
        if "not modified" in str(e):
            return
        logger.debug("screen edit failed, sending new message", exc_info=True)
    assert callback.bot is not None
    await send(callback.bot, callback.from_user.id, text, reply_markup, cover=cover, image=image)
