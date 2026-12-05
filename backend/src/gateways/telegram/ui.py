"""Кнопки с иконкой из набора бота."""

from __future__ import annotations

from typing import Any

from aiogram.types import InlineKeyboardButton

from src.shared.emoji import icon_id


def button(text: str, icon: str | None = None, **kwargs: Any) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=text, icon_custom_emoji_id=icon_id(icon) if icon else None, **kwargs
    )


def site_button(text: str, path: str = "", icon: str | None = "web") -> InlineKeyboardButton:
    """Кнопка на страницу сайта: внутри Telegram мини-аппом, если он настроен."""
    from aiogram.types import WebAppInfo

    from src.config import settings

    if settings.TELEGRAM_WEBAPP_URL:
        return button(text, icon, web_app=WebAppInfo(url=settings.TELEGRAM_WEBAPP_URL + path))
    return button(text, icon, url=settings.SITE_URL + path)
