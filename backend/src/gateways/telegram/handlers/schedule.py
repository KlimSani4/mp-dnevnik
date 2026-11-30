"""Schedule command handlers."""

import logging
import re
from datetime import date, datetime, timedelta, timezone
from html import escape
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from src.core.services.class_reminder import looks_online
from src.core.services.daily_digest import deadline_when, plural
from src.gateways.telegram import rich
from src.gateways.telegram.ui import button
from src.shared.emoji import ic

logger = logging.getLogger(__name__)
router = Router(name="schedule")

MOSCOW_TZ = timezone(timedelta(hours=3))

WEEKDAY_NAMES = {
    1: "Понедельник",
    2: "Вторник",
    3: "Среда",
    4: "Четверг",
    5: "Пятница",
    6: "Суббота",
    7: "Воскресенье",
}


WEEKDAY_SHORT = {1: "Пн", 2: "Вт", 3: "Ср", 4: "Чт", 5: "Пт", 6: "Сб", 7: "Вс"}


def today_moscow() -> date:
    return datetime.now(MOSCOW_TZ).date()


def extract_link(raw_data: Any) -> str | None:
    """Extract online class link from raw rasp.dmami.ru data."""
    if not isinstance(raw_data, dict):
        return None
    auditories = raw_data.get("auditories", [])
    for aud in auditories:
        title = aud.get("title", "")
        match = re.search(r'href="([^"]+)"', title)
        if match:
            return match.group(1)
    return None


MONTHS_GEN = (
    "января",
    "февраля",
    "марта",
    "апреля",
    "мая",
    "июня",
    "июля",
    "августа",
    "сентября",
    "октября",
    "ноября",
    "декабря",
)


def short_name(full: str) -> str:
    """«Иванов Иван Иванович» → «Иванов И. И.»"""
    parts = full.split()
    if len(parts) < 2 or any(p.endswith(".") for p in parts[1:]):
        return full
    return parts[0] + " " + " ".join(p[0] + "." for p in parts[1:3])


def _hm(value: Any) -> str:
    return str(value or "")[:5]


def format_day_full(target_date: date, entries: list[dict[str, Any]], group_code: str) -> str:
    """День расписания (rich HTML): таблица пар, преподаватели — в раскрывашке."""
    weekday = WEEKDAY_NAMES.get(target_date.isoweekday(), "")
    title = (
        f"<h3>{ic('digest')} {weekday}, {target_date.day} {MONTHS_GEN[target_date.month - 1]}</h3>"
    )
    if not entries:
        return f"{title}<p><i>{escape(group_code)}</i></p><p>Пар нет.</p>"

    n = len(entries)
    span = f"{_hm(entries[0].get('start_time'))}–{_hm(entries[-1].get('end_time'))}"
    rows, teachers = [], []
    for e in entries:
        subject = e.get("subject") or {}
        name = subject.get("name", "—") if isinstance(subject, dict) else str(subject)
        kind = (e.get("lesson_type") or "").lower()
        link = extract_link(e.get("raw_data"))
        room = e.get("room") or e.get("location") or ""
        if link:
            where = f'<a href="{escape(link, quote=True)}">онлайн</a>'
        elif room and looks_online(room):
            where = "онлайн"  # «Webinar» из расписания Политеха
        else:
            where = escape(room) or "—"
        what = f"<b>{escape(name)}</b>" + (f" · <i>{escape(kind)}</i>" if kind else "")
        rows.append(
            f"<tr><td>{_hm(e.get('start_time'))}–{_hm(e.get('end_time'))}</td>"
            f"<td>{what}</td><td>{where}</td></tr>"
        )
        if e.get("teacher"):
            teachers.append(
                f"<li>{_hm(e.get('start_time'))} {escape(name)} — "
                f"{escape(short_name(e['teacher']))}</li>"
            )
    out = (
        f"{title}<p><i>{escape(group_code)} · {n} {plural(n, 'пара', 'пары', 'пар')}, "
        f"{span}</i></p><table compact striped>{''.join(rows)}</table>"
    )
    if teachers:
        out += f"<details><summary>{ic('teacher')} Преподаватели</summary><ul>{''.join(teachers)}</ul></details>"
    return out


def schedule_keyboard(target_date: date) -> InlineKeyboardMarkup:
    """Build navigation keyboard for schedule."""
    today = today_moscow()
    prev_date = target_date - timedelta(days=1)
    next_date = target_date + timedelta(days=1)

    prev_label = WEEKDAY_SHORT[prev_date.isoweekday()] + f" {prev_date.strftime('%d.%m')}"
    next_label = WEEKDAY_SHORT[next_date.isoweekday()] + f" {next_date.strftime('%d.%m')}"

    row1 = [
        button(prev_label, "back", callback_data=f"sched:{prev_date.isoformat()}"),
        button(next_label, "next", callback_data=f"sched:{next_date.isoformat()}"),
    ]

    row2 = []
    if target_date != today:
        row2.append(button("Сегодня", "digest", callback_data=f"sched:{today.isoformat()}"))

    tomorrow = today + timedelta(days=1)
    if target_date != tomorrow:
        row2.append(button("Завтра", "quiet", callback_data=f"sched:{tomorrow.isoformat()}"))

    rows = [row1]
    if row2:
        rows.append(row2)

    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _get_user_group(session: Any, tg_id: str) -> tuple[Any, Any] | tuple[None, None]:
    """Return (identity, group) or (None, None)."""
    from src.core.repositories.group import StudentRepository
    from src.core.repositories.user import IdentityRepository

    identity_repo = IdentityRepository(session)
    identity = await identity_repo.get_by_external("telegram", tg_id)
    if not identity:
        return None, None

    student_repo = StudentRepository(session)
    students = await student_repo.get_user_students(identity.user_id)
    if not students:
        return identity, None

    return identity, students[0].group


async def _render_schedule(
    session: Any,
    identity: Any,
    group: Any,
    target_date: date,
) -> tuple[str, InlineKeyboardMarkup]:
    """Fetch and format schedule for given date. Returns (text, keyboard)."""
    from src.core.services.schedule import ScheduleService

    try:
        schedule_service = ScheduleService(session)
        day = await schedule_service.get_day_schedule(
            group.code, target_date, user_id=identity.user_id
        )
        entries = [e.model_dump() for e in day.entries] if day.entries else []
        text = format_day_full(target_date, entries, group.code)
    except Exception:
        logger.exception("schedule load failed")
        text = (
            f"<h3>{ic('digest')} Расписание {escape(group.code)}</h3>"
            "<p>Не удалось загрузить расписание. Попробуйте через пару минут.</p>"
        )

    return text, schedule_keyboard(target_date)


@router.message(Command("schedule"))
async def cmd_schedule(message: Message) -> None:
    """Handle /schedule — today's schedule."""
    from src.gateways.telegram.deps import get_session

    tg_user = message.from_user
    if not tg_user:
        return

    async with get_session() as session:
        identity, group = await _get_user_group(session, str(tg_user.id))

        if not identity:
            await message.answer(
                f"{ic('digest')} <b>Расписание</b>\n\nСначала зарегистрируйся: /start",
                parse_mode="HTML",
            )
            return
        if not group:
            await message.answer(
                f"{ic('digest')} <b>Расписание</b>\n\nУкажи группу в /settings.", parse_mode="HTML"
            )
            return

        text, keyboard = await _render_schedule(session, identity, group, today_moscow())

    await rich.answer(message, text, keyboard)


@router.message(Command("today"))
async def cmd_today(message: Message) -> None:
    """Handle /today — alias for /schedule."""
    from src.gateways.telegram.deps import get_session

    tg_user = message.from_user
    if not tg_user:
        return

    async with get_session() as session:
        identity, group = await _get_user_group(session, str(tg_user.id))

        if not identity:
            await message.answer(
                f"{ic('digest')} <b>Расписание</b>\n\nСначала зарегистрируйся: /start",
                parse_mode="HTML",
            )
            return
        if not group:
            await message.answer(
                f"{ic('digest')} <b>Расписание</b>\n\nУкажи группу в /settings.", parse_mode="HTML"
            )
            return

        text, keyboard = await _render_schedule(session, identity, group, today_moscow())

    await rich.answer(message, text, keyboard)


@router.message(Command("tomorrow"))
async def cmd_tomorrow(message: Message) -> None:
    """Handle /tomorrow — tomorrow's schedule."""
    from src.gateways.telegram.deps import get_session

    tg_user = message.from_user
    if not tg_user:
        return

    async with get_session() as session:
        identity, group = await _get_user_group(session, str(tg_user.id))

        if not identity:
            await message.answer(
                f"{ic('digest')} <b>Расписание</b>\n\nСначала зарегистрируйся: /start",
                parse_mode="HTML",
            )
            return
        if not group:
            await message.answer(
                f"{ic('digest')} <b>Расписание</b>\n\nУкажи группу в /settings.", parse_mode="HTML"
            )
            return

        tomorrow = today_moscow() + timedelta(days=1)
        text, keyboard = await _render_schedule(session, identity, group, tomorrow)

    await rich.answer(message, text, keyboard)


@router.callback_query(F.data.startswith("sched:"))
async def cb_schedule(callback: CallbackQuery) -> None:
    """Handle schedule day navigation."""
    from src.gateways.telegram.deps import get_session

    tg_user = callback.from_user
    if not tg_user or not callback.message:
        await callback.answer()
        return

    date_str = callback.data.split(":", 1)[1]  # type: ignore[union-attr]
    try:
        target_date = date.fromisoformat(date_str)
    except ValueError:
        await callback.answer("Неверная дата")
        return

    async with get_session() as session:
        identity, group = await _get_user_group(session, str(tg_user.id))

        if not identity or not group:
            await callback.answer("Сначала зарегистрируйся: /start")
            return

        text, keyboard = await _render_schedule(session, identity, group, target_date)

    await callback.answer()
    await rich.show(callback, text, keyboard)


def format_deadline(assignment: Any) -> str:
    """Строка таблицы /deadlines: срок, задание, предмет."""
    subject_name = assignment.subject.name if assignment.subject else "—"
    when = deadline_when(assignment.deadline, today_moscow()) if assignment.deadline else "—"
    urgent = getattr(assignment, "priority", "normal") in ("urgent", "high")
    title = f"<b>{escape(assignment.title)}</b>"
    if urgent:
        title = f"{ic('urgent')} {title}"
    return f"<tr><td>{when}</td><td>{title}</td><td>{escape(subject_name)}</td></tr>"


@router.message(Command("deadlines"))
async def cmd_deadlines(message: Message) -> None:
    """Handle /deadlines — upcoming deadlines."""
    from src.core.repositories.assignment import AssignmentRepository
    from src.gateways.telegram.deps import get_session

    tg_user = message.from_user
    if not tg_user:
        return

    async with get_session() as session:
        identity, group = await _get_user_group(session, str(tg_user.id))

        if not identity:
            await message.answer(
                f"{ic('deadline')} <b>Дедлайны</b>\n\nСначала зарегистрируйся: /start",
                parse_mode="HTML",
            )
            return
        if not group:
            await message.answer(
                f"{ic('deadline')} <b>Дедлайны</b>\n\nУкажи группу в /settings.", parse_mode="HTML"
            )
            return

        assignment_repo = AssignmentRepository(session)
        deadlines = await assignment_repo.get_upcoming_deadlines(group.id, days=14, limit=10)

        if not deadlines:
            await rich.answer(
                message,
                f"<h3>{ic('deadline')} Дедлайны</h3>"
                f"<p><i>{escape(group.code)} · ближайшие две недели</i></p>"
                "<p>Ближайших дедлайнов нет.</p>"
                "<footer>Добавить задание — на "
                "<a href='https://nexora.digitaldrugs.tech'>сайте</a></footer>",
            )
            return

        rows = "".join(format_deadline(d) for d in deadlines)
        text = (
            f"<h3>{ic('deadline')} Дедлайны</h3>"
            f"<p><i>{escape(group.code)} · ближайшие две недели</i></p>"
            f"<table compact striped>{rows}</table>"
        )

    await rich.answer(message, text)
