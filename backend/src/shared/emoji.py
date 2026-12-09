"""Иконки бота: кастомные эмодзи из набора, собранного scripts/make_emoji.py.

ic("deadline") — для HTML-текста, icon_id("deadline") — для icon_custom_emoji_id кнопки.
Когда TELEGRAM_CUSTOM_EMOJI выключен, текст получает обычный эмодзи, а кнопка — ничего:
подпись кнопки и так понятна, обычный эмодзи на ней только шумит.
"""

from __future__ import annotations

import json
from pathlib import Path

from src.config import settings

_DATA = json.loads((Path(__file__).with_name("emoji.json")).read_text(encoding="utf-8"))
IDS: dict[str, str] = _DATA["ids"]
FALLBACK: dict[str, str] = _DATA["fallback"]


def ic(key: str) -> str:
    fallback = FALLBACK[key]
    if not settings.TELEGRAM_CUSTOM_EMOJI:
        return fallback
    return f'<tg-emoji emoji-id="{IDS[key]}">{fallback}</tg-emoji>'


def icon_id(key: str) -> str | None:
    return IDS[key] if settings.TELEGRAM_CUSTOM_EMOJI else None
