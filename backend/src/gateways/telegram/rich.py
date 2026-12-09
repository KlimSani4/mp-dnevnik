"""Экраны бота на Rich Messages (Bot API 10.1+): заголовки, таблицы, раскрывашки.

Если Telegram отказал (старый клиент API, неподдержанный тег), уходит то же содержимое
обычным HTML-сообщением — человек получит слова, пусть и без вёрстки.
"""

from __future__ import annotations

import html as html_mod
import logging
import re
from typing import Any

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputRichMessage,
    Message,
)

logger = logging.getLogger(__name__)


def esc(text: object) -> str:
    return html_mod.escape(str(text), quote=False)


_BLOCK = ("<h", "<p", "<table", "<ul", "<ol", "<details", "<blockquote", "<footer", "<hr")


def from_text(text: str) -> str:
    """Обычный HTML с переносами → rich: строка — абзац, строки «• …» — список.

    Rich HTML, как браузер, склеивает переносы, поэтому старые тексты без этого
    шага слиплись бы в одну строку. Уже свёрстанное не трогаем.
    """
    if text.lstrip().startswith(_BLOCK):
        return text
    out: list[str] = []
    items: list[str] = []
    for line in [*text.split("\n"), ""]:
        line = line.strip()
        if line.startswith("• "):
            items.append(f"<li>{line[2:]}</li>")
            continue
        if items:
            out.append(f"<ul>{''.join(items)}</ul>")
            items = []
        if line:
            out.append(f"<p>{line}</p>")
    return "".join(out)


_BUTTON = re.compile(r"<tg-button\b([^>]*)>(.*?)</tg-button>", re.S)
_ROW = re.compile(r"<tg-button-row\b[^>]*>(.*?)</tg-button-row>", re.S)


def _attr(attrs: str, name: str) -> str | None:
    m = re.search(rf'\b{name}="([^"]*)"', attrs)
    return html_mod.unescape(m.group(1)) if m else None


def _to_button(attrs: str, label: str) -> InlineKeyboardButton | None:
    text = html_mod.unescape(re.sub(r"<[^>]+>", "", label)).strip()
    kind = _attr(attrs, "type")
    if kind == "callback_data" and (data := _attr(attrs, "data")):
        return InlineKeyboardButton(text=text, callback_data=data)
    if kind == "url" and (url := _attr(attrs, "url")):
        return InlineKeyboardButton(text=text, url=url)
    return None  # disabled, copy_text и прочее в обычной клавиатуре не повторяем


def _button_rows(rich: str) -> list[list[InlineKeyboardButton]]:
    """Кнопки из текста экрана: tg-button-row — одна строка, одиночная кнопка — своя."""
    rows: list[list[InlineKeyboardButton]] = []

    def row(m: re.Match[str]) -> str:
        btns = [b for a, t in _BUTTON.findall(m.group(1)) if (b := _to_button(a, t))]
        if btns:
            rows.append(btns)
        return ""

    rest = _ROW.sub(row, rich)
    for a, t in _BUTTON.findall(rest):
        if b := _to_button(a, t):
            rows.append([b])
    return rows


def plain_markup(rich: str, markup: InlineKeyboardMarkup | None) -> InlineKeyboardMarkup | None:
    """Клавиатура для обычного сообщения: кнопки из текста сверху, потом reply_markup."""
    rows = _button_rows(rich)
    if not rows:
        return markup
    return InlineKeyboardMarkup(
        inline_keyboard=[*rows, *(markup.inline_keyboard if markup else [])]
    )


def plain(rich: str) -> str:
    """Rich HTML → HTML обычного сообщения: те же слова, без блочных тегов."""
    s = _ROW.sub("", rich)
    s = _BUTTON.sub("", s)
    s = re.sub(r"<h[1-6][^>]*>(.*?)</h[1-6]>", r"<b>\1</b>\n", s, flags=re.S)
    s = re.sub(r'<input type="checkbox" checked>', "✓ ", s)
    s = re.sub(r'<input type="checkbox">', "○ ", s)
    s = re.sub(r"<li[^>]*>(.*?)</li>", r"• \1\n", s, flags=re.S)
    s = re.sub(r"</?(?:ul|ol)[^>]*>", "", s)
    s = re.sub(
        r"<details[^>]*><summary>(.*?)</summary>(.*?)</details>",
        r"<blockquote expandable><b>\1</b>\n\2</blockquote>",
        s,
        flags=re.S,
    )
    s = re.sub(
        r"<tr>(.*?)</tr>",
        lambda m: (
            " · ".join(
                c.strip()
                for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", m.group(1), flags=re.S)
                if c.strip()
            )
            + "\n"
        ),
        s,
        flags=re.S,
    )
    s = re.sub(r"</?table[^>]*>|<caption>.*?</caption>", "", s, flags=re.S)
    s = re.sub(r"<footer>(.*?)</footer>", r"<i>\1</i>", s, flags=re.S)
    s = re.sub(r"<mark>(.*?)</mark>", r"<b>\1</b>", s, flags=re.S)
    s = re.sub(r"<p>(.*?)</p>", r"\1\n", s, flags=re.S)
    s = re.sub(r"<hr\s*/?>", "", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def text_of(rich: str) -> str:
    """Голый текст — для логов и проверок в тестах."""
    return html_mod.unescape(re.sub(r"<[^>]+>", "", plain(rich)))


async def send(
    bot: Bot,
    chat_id: int,
    rich: str,
    reply_markup: InlineKeyboardMarkup | None = None,
    **kwargs: Any,
) -> Message:
    try:
        return await bot.send_rich_message(
            chat_id=chat_id,
            rich_message=InputRichMessage(html=from_text(rich)),
            reply_markup=reply_markup,
            **kwargs,
        )
    except TelegramBadRequest as e:
        logger.warning("rich send refused, plain fallback: %s", e)
        return await bot.send_message(
            chat_id,
            plain(rich),
            reply_markup=plain_markup(rich, reply_markup),
            disable_web_page_preview=True,
            **kwargs,
        )


async def answer(
    message: Message, rich: str, reply_markup: InlineKeyboardMarkup | None = None
) -> Message:
    assert message.bot is not None
    return await send(message.bot, message.chat.id, rich, reply_markup)


async def edit(
    message: Message, rich: str, reply_markup: InlineKeyboardMarkup | None = None
) -> None:
    assert message.bot is not None
    try:
        await message.bot.edit_message_text(
            chat_id=message.chat.id,
            message_id=message.message_id,
            rich_message=InputRichMessage(html=from_text(rich)),
            reply_markup=reply_markup,
        )
    except TelegramBadRequest as e:
        if "not modified" in str(e):
            return
        logger.warning("rich edit refused, plain fallback: %s", e)
        try:
            await message.edit_text(
                plain(rich),
                reply_markup=plain_markup(rich, reply_markup),
                disable_web_page_preview=True,
            )
        except TelegramBadRequest as e2:
            if "not modified" not in str(e2):
                raise


async def show(
    callback: CallbackQuery, rich: str, reply_markup: InlineKeyboardMarkup | None = None
) -> None:
    """Обновить экран в сообщении с нажатой кнопкой; не вышло — прислать новым."""
    msg = callback.message
    if isinstance(msg, Message):
        try:
            await edit(msg, rich, reply_markup)
            return
        except TelegramBadRequest:
            logger.debug("rich show: edit failed, sending new", exc_info=True)
    assert callback.bot is not None
    await send(callback.bot, callback.from_user.id, rich, reply_markup)
