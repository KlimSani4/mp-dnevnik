"""Кнопки с иконкой из набора бота."""

from __future__ import annotations

from typing import Any

from aiogram.types import InlineKeyboardButton

from src.shared.emoji import icon_id


def button(text: str, icon: str | None = None, **kwargs: Any) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=text, icon_custom_emoji_id=icon_id(icon) if icon else None, **kwargs
    )
