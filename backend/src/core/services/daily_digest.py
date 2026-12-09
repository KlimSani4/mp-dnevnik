"""Тексты ежедневной сводки бота: пары на день и ближайшие дедлайны (#135, #32).

Только форматирование, без базы и Telegram, чтобы текст можно было проверить тестами.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta, timezone
from html import escape

from src.shared.emoji import ic

MOSCOW_TZ = timezone(timedelta(hours=3))

SUBJECT_MAX = 48  # длинные названия предметов обрезаем, чтобы строка помещалась в экран
DEADLINE_DAYS = 3  # дедлайны: сегодня и ещё два дня
DEADLINE_MAX = 5


@dataclass(frozen=True)
class DigestLesson:
    subject: str
    start: time
    end: time | None = None
    lesson_type: str | None = None
    place: str | None = None


@dataclass(frozen=True)
class DigestDeadline:
    title: str
    subject: str
    deadline: datetime


def plural(n: int, one: str, few: str, many: str) -> str:
    """Форма слова для числа: 1 пара, 2 пары, 5 пар."""
    n = abs(n) % 100
    if 11 <= n <= 14:
        return many
    if n % 10 == 1:
        return one
    if 2 <= n % 10 <= 4:
        return few
    return many


def shorten(text: str, limit: int = SUBJECT_MAX) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def unique_lessons(lessons: Iterable[DigestLesson]) -> list[DigestLesson]:
    """Одна пара — одна строка: одинаковые записи (время, предмет, место) схлопываются."""
    seen: set[tuple[time, str, str | None]] = set()
    out: list[DigestLesson] = []
    for lesson in sorted(lessons, key=lambda x: x.start):
        key = (lesson.start, lesson.subject, lesson.place)
        if key in seen:
            continue
        seen.add(key)
        out.append(lesson)
    return out


def _place(place: str | None) -> str:
    if not place:
        return ""
    low = place.lower()
    # «Webinar» из расписания Политеха — для человека это просто «онлайн»
    if any(w in low for w in ("webinar", "вебинар", "онлайн", "online", "zoom")):
        return "онлайн"
    return escape(place)


def deadline_when(deadline: datetime, today: date) -> str:
    local = (deadline if deadline.tzinfo else deadline.replace(tzinfo=UTC)).astimezone(MOSCOW_TZ)
    days = (local.date() - today).days
    day = {0: "сегодня", 1: "завтра"}.get(days, local.strftime("%d.%m"))
    # Время показываем, только если это не «конец дня»
    if (local.hour, local.minute) in ((23, 59), (0, 0)):
        return day
    return f"{day} до {local.strftime('%H:%M')}"


def format_morning(
    lessons: Sequence[DigestLesson],
    deadlines: Sequence[DigestDeadline],
    today: date,
) -> str:
    """Утреннее сообщение (HTML для Telegram)."""
    return _format_day(
        lessons,
        deadlines,
        today,
        header=f"{ic('morning')} Сегодня",
        empty=f"{ic('morning')} Сегодня пар нет",
    )


def format_evening(
    lessons: Sequence[DigestLesson],
    deadlines: Sequence[DigestDeadline],
    today: date,
) -> str:
    """Вечерняя сводка на завтра (HTML для Telegram). today — сегодняшний день."""
    return _format_day(
        lessons,
        deadlines,
        today,
        header=f"{ic('quiet')} Завтра",
        empty=f"{ic('quiet')} Завтра пар нет",
    )


def _format_day(
    lessons: Sequence[DigestLesson],
    deadlines: Sequence[DigestDeadline],
    today: date,
    *,
    header: str,
    empty: str,
) -> str:
    """Rich HTML: заголовок, таблица пар, таблица дедлайнов."""
    lessons = unique_lessons(lessons)
    parts: list[str] = []

    if lessons:
        n = len(lessons)
        first, last = lessons[0], lessons[-1]
        span = first.start.strftime("%H:%M")
        if last.end:
            span += f"–{last.end.strftime('%H:%M')}"
        parts.append(f"<h3>{header} · {n} {plural(n, 'пара', 'пары', 'пар')}, {span}</h3>")
        rows = []
        for lesson in lessons:
            what = f"<b>{escape(shorten(lesson.subject))}</b>"
            if lesson.lesson_type:
                what += f" · <i>{escape(lesson.lesson_type.lower())}</i>"
            rows.append(
                f"<tr><td>{lesson.start.strftime('%H:%M')}</td><td>{what}</td>"
                f"<td>{_place(lesson.place)}</td></tr>"
            )
        parts.append(f"<table compact striped>{''.join(rows)}</table>")
    else:
        parts.append(f"<h3>{empty}</h3>")

    if deadlines:
        shown = sorted(deadlines, key=lambda d: d.deadline)[:DEADLINE_MAX]
        rows = [
            f"<tr><td>{deadline_when(d.deadline, today)}</td>"
            f"<td><b>{escape(shorten(d.title, 60))}</b></td>"
            f"<td>{escape(shorten(d.subject, 32))}</td></tr>"
            for d in shown
        ]
        parts.append(f"<h4>{ic('deadline')} Дедлайны</h4><table compact>{''.join(rows)}</table>")
        rest = len(deadlines) - len(shown)
        if rest > 0:
            parts.append(f"<p><i>…и ещё {rest} — /deadlines</i></p>")

    return "".join(parts)


def format_deadline_reminder(title: str, subject: str, deadline: datetime, hours: int) -> str:
    """Напоминание о дедлайне за сутки (hours=24) или за 3 часа (HTML для Telegram)."""
    local = (deadline if deadline.tzinfo else deadline.replace(tzinfo=UTC)).astimezone(MOSCOW_TZ)
    when = local.strftime("%H:%M")
    left = f"сдать завтра до {when}" if hours >= 24 else f"осталось {hours} часа, до {when}"
    return (
        f"{ic('deadline')} <b>{escape(shorten(title, 80))}</b>\n{escape(shorten(subject))} · {left}"
    )
