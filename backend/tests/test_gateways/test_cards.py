"""Картинки бота: рисуются, укладываются в размеры, подпись к расписанию — по делу."""

from __future__ import annotations

import io
from datetime import date, time

from PIL import Image

from src.gateways.telegram import cards
from src.gateways.telegram.handlers import schedule


def _size(png: bytes) -> tuple[int, int]:
    return Image.open(io.BytesIO(png)).size


def test_every_cover_renders() -> None:
    for key in cards.COVERS:
        assert _size(cards.cover(key)) == (cards.W, 520)


def test_day_card_grows_with_lessons_and_survives_long_names() -> None:
    lesson = cards.CardLesson(
        time(10, 40),
        time(12, 10),
        "Автоматизация процессов жизненного цикла программного обеспечения " * 3,
        "Лабораторная работа",
        "Ав5108",
        "Петрова Анна Сергеевна",
    )
    empty = _size(cards.day_card("Суббота", "29 ноября", "231-329", []))
    full = _size(
        cards.day_card(
            "Понедельник",
            "30 ноября",
            "231-329",
            [lesson] * 5,
            [cards.CardDeadline("сегодня до 18:00", "Отчёт " * 20, "Практика", hot=True)],
            eyebrow="Завтра",
        )
    )
    assert empty[0] == full[0] == cards.W
    assert full[1] > empty[1]


def test_short_teacher_name() -> None:
    assert cards._short_name("Иванов Иван Иванович") == "Иванов И. И."
    assert cards._short_name("Сидоров П. П.") == "Сидоров П. П."


def test_schedule_caption_keeps_online_links() -> None:
    entries = [
        {
            "subject": {"name": "Базы <данных>"},
            "start_time": time(9, 0),
            "end_time": time(10, 30),
            "raw_data": {"auditories": [{"title": '<a href="https://example.org/x">Вебинар</a>'}]},
        }
    ]
    caption = schedule.day_caption(date(2026, 11, 30), entries, "231-329")
    assert "Понедельник, 30.11" in caption and "1 пара" in caption
    assert "Базы &lt;данных&gt;" in caption
    assert 'href="https://example.org/x"' in caption
    assert schedule.card_lessons(entries)[0].online
