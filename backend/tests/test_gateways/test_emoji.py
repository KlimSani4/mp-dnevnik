"""Иконки бота: свои эмодзи, когда включены, и обычные, когда нет."""

from __future__ import annotations

import pytest

from src.config import settings
from src.gateways.telegram.handlers import notify as n
from src.gateways.telegram.ui import button
from src.shared import emoji


def test_every_icon_has_id_and_fallback() -> None:
    assert emoji.IDS.keys() == emoji.FALLBACK.keys()
    assert all(v.isdigit() for v in emoji.IDS.values())


def test_off_gives_plain_emoji_and_bare_buttons(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "TELEGRAM_CUSTOM_EMOJI", False)
    assert emoji.ic("deadline") == "⏰"
    assert button("Сдал", "done", callback_data="x").icon_custom_emoji_id is None


def test_on_wraps_fallback_in_tg_emoji(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "TELEGRAM_CUSTOM_EMOJI", True)
    eid = emoji.IDS["deadline"]
    assert emoji.ic("deadline") == f'<tg-emoji emoji-id="{eid}">⏰</tg-emoji>'
    assert button("Сдал", "done", callback_data="x").icon_custom_emoji_id == emoji.IDS["done"]
    # экран /notify: у переключателей иконки своего типа
    _, kb = n.settings_view(n.Prefs({}, {}))
    first = kb.inline_keyboard[0][0]
    assert first.text == "Дедлайны: вкл"
    assert first.icon_custom_emoji_id == emoji.IDS["deadline"]
