"""Экраны мастера и /notify (#32): без Telegram и базы."""

import uuid

from aiogram.types import InlineKeyboardMarkup

from src.core.models.notification import NotificationType as T
from src.gateways.telegram.handlers import notify as n
from src.gateways.telegram.rich import text_of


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
    plain = text_of(text)
    assert "Дедлайны · за сутки и за 3 часа, если не сдано" in plain
    assert "Сводка · выключена" in plain
    assert "Перед парой · выключено" in plain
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
    assert "Сводка · каждый день в 07:30, пары на сегодня" in text_of(text)


def test_everything_off_reads_plainly() -> None:
    p = n.Prefs({T.DEADLINE: False}, {"notify": {"quiet": "off", "queue_open": False}})
    lines = text_of(n.summary(p)).splitlines()
    assert [line.split(" ", 1)[1] for line in lines] == [
        "Дедлайны · выключены",
        "Очередь · только когда подходит ваша",
        "Сводка · выключена",
        "Перед парой · выключено",
        "Только на переменах · нет",
        "Тишина · нет",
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


def test_rich_from_text_keeps_lines_and_lists() -> None:
    from src.gateways.telegram.rich import from_text, plain

    assert from_text("Раз\n\n• два\n• три\nчетыре") == (
        "<p>Раз</p><ul><li>два</li><li>три</li></ul><p>четыре</p>"
    )
    assert from_text("<h3>Уже rich</h3>") == "<h3>Уже rich</h3>"
    # запасной путь: таблица становится строками через точку
    assert plain("<table><tr><td>a</td><td>b</td></tr></table>") == "a · b"


def test_rich_fallback_moves_buttons_to_keyboard() -> None:
    from src.gateways.telegram.rich import plain, plain_markup
    from src.gateways.telegram.ui import button

    screen = (
        "<p>Лаба 3</p>"
        '<tg-button-row><tg-button type="callback_data" data="done:1" style="success">Сдал'
        '</tg-button><tg-button type="disabled">Позже</tg-button></tg-button-row>'
        '<p><tg-button type="url" url="https://x.test">Сайт</tg-button></p>'
    )
    base = InlineKeyboardMarkup(inline_keyboard=[[button("Выкл", callback_data="mute")]])
    kb = plain_markup(screen, base)
    assert kb is not None
    rows = [[(b.text, b.callback_data or b.url) for b in r] for r in kb.inline_keyboard]
    assert rows == [[("Сдал", "done:1")], [("Сайт", "https://x.test")], [("Выкл", "mute")]]
    assert "Сдал" not in plain(screen) and "Лаба 3" in plain(screen)
    assert plain_markup("<p>нет кнопок</p>", base) is base
