"""Экраны мастера и /notify (#32): без Telegram и базы."""

import uuid

from aiogram.types import InlineKeyboardMarkup

from src.core.models.notification import NotificationType as T
from src.gateways.telegram.handlers import notify as n


def _callbacks(kb: InlineKeyboardMarkup) -> list[str]:
    return [b.callback_data for row in kb.inline_keyboard for b in row if b.callback_data]


def _texts(kb: InlineKeyboardMarkup) -> list[str]:
    return [b.text for row in kb.inline_keyboard for b in row]


def test_callback_data_fits_telegram_limit() -> None:
    views = [n.wizard_mode(), n.wizard_time(3), n.wizard_remind(4), n.wizard_quiet(2)]
    p = n.Prefs({T.DIGEST: True, T.CLASS_REMINDER: True}, {})
    views += [n.settings_view(p), n.wizard_done(p)]
    data = [c for _, kb in views for c in _callbacks(kb)]
    data.append(n.DoneCb(assignment=uuid.uuid4().hex).pack())
    data += [n.MuteCb(type=t.value).pack() for t in T]
    assert all(len(c.encode()) <= 64 for c in data), max(data, key=len)


def test_wizard_offers_three_levels() -> None:
    _, kb = n.wizard_mode()
    assert [n.WizCb.unpack(c).value for c in _callbacks(kb)] == ["quiet", "digest", "all"]


def test_default_screen_is_quiet() -> None:
    text, kb = n.settings_view(n.Prefs({}, {}))
    assert "<b>Дедлайны</b> · за сутки и за 3 часа, если не сдано" in text
    assert "<b>Сводка</b> · выключена" in text
    assert "<b>Перед парой</b> · выключено" in text
    labels = _texts(kb)
    assert "Сводка: выкл" in labels
    assert "Перед парой: выкл" in labels
    # выбор времени и минут появляется только у включённых
    assert not any("20:00" in label for label in labels)


def test_screen_shows_choices_when_enabled() -> None:
    p = n.Prefs(
        {T.DIGEST: True, T.CLASS_REMINDER: True},
        {"notify": {"digest_time": "0730"}, "class_reminder_minutes": 10},
    )
    text, kb = n.settings_view(p)
    labels = _texts(kb)
    assert "· 07:30 ·" in labels
    assert "· за 10 мин ·" in labels
    assert "<b>Сводка</b> · каждый день в 07:30, пары на сегодня" in text


def test_everything_off_reads_plainly() -> None:
    p = n.Prefs({T.DEADLINE: False}, {"notify": {"quiet": "off"}})
    assert n.summary(p).splitlines() == [
        "⏰ <b>Дедлайны</b> · выключены",
        "📅 <b>Сводка</b> · выключена",
        "🔔 <b>Перед парой</b> · выключено",
        "🌙 <b>Тишина</b> · нет",
    ]


def test_quiet_choice_marks_current() -> None:
    _, kb = n.settings_view(n.Prefs({}, {"notify": {"quiet": "0-9"}}))
    labels = _texts(kb)
    assert "· Тишина 00–09 ·" in labels
    assert "Тишина 23–08" in labels
    assert "Без тишины" in labels


def test_wizard_step_counter() -> None:
    assert "Шаг 2 из 2" in n.wizard_quiet(2)[0]
    assert "Шаг 2 из 4" in n.wizard_time(4)[0]
    assert n._steps(n.Prefs(np_all(), {})) == 4


def np_all() -> dict[T, bool]:
    from src.core.services.notify_prefs import PRESETS

    return PRESETS["all"]
