"""Уведомления об изменении расписания (#41).

Изменения приходят из двух мест:
- синхронизация с rasp.dmami.ru: пару убрали, добавили, перенесли, сменили время,
  аудиторию или преподавателя (заболел преподаватель — пару убирают с сайта вуза);
- участник группы: староста отменил пару, сменил аудиторию, перевёл в онлайн, снял
  отмену; кто-то добавил или удалил событие для всей группы.

У каждого изменения — источник: rasp.dmami.ru или кто именно и в какой роли.

Сообщаем только о парах в ближайшие WINDOW_DAYS дней: правка расписания на конец
семестра никому не нужна в Telegram. Каждое изменение пишется в schedule_changes —
по ним сайт показывает предупреждение на главной и отметку на паре.
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from html import escape
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.models.group import Student, StudentRole
from src.core.models.notification import Notification, NotificationPreference, NotificationType
from src.core.models.schedule import ScheduleChange, ScheduleChangeKind, ScheduleEntry
from src.core.models.user import User
from src.core.repositories.schedule import entry_applies_on

logger = logging.getLogger(__name__)

WINDOW_DAYS = 14
MAX_LINES = 8
TITLE = "Изменения в расписании"
# Поля пары, смену которых студент должен заметить
TRACKED = ("start_time", "end_time", "room", "location", "teacher", "lesson_type")
WEEKDAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")
FIELD_NAMES = {
    "start_time": "начало",
    "end_time": "конец",
    "room": "аудитория",
    "location": "корпус",
    "teacher": "преподаватель",
    "lesson_type": "тип",
    "format": "формат",
    "link": "ссылка",
}


SOURCE_RASP = "rasp"
SOURCE_GROUP = "group"
ROLE_LABEL = {
    StudentRole.STAROSTA.value: "Староста",
    StudentRole.DEPUTY.value: "Заместитель старосты",
    StudentRole.ASSISTANT.value: "Помощник старосты",
    StudentRole.STUDENT.value: "Участник группы",
    "teacher": "Преподаватель",
    "moderator": "Модератор",
}


@dataclass
class Author:
    """Кто изменил расписание группы."""

    id: uuid.UUID
    name: str
    role: str  # starosta / deputy / assistant / student / teacher / moderator


async def author_for(session: AsyncSession, user_id: uuid.UUID, group_id: uuid.UUID) -> Author:
    """Имя и роль автора изменения в этой группе."""
    user = await session.get(User, user_id)
    role = (
        await session.execute(
            select(Student.role).where(Student.user_id == user_id, Student.group_id == group_id)
        )
    ).scalar_one_or_none()
    if user is not None and user.is_teacher:
        role_name = "teacher"
    elif role is not None:
        role_name = str(role.value if hasattr(role, "value") else role)
    elif user is not None and user.is_moderator:
        role_name = "moderator"
    else:
        role_name = StudentRole.STUDENT.value
    name = (user.display_name if user else None) or "без имени"
    return Author(id=user_id, name=name, role=role_name)


def source_label(source: str, author_name: str | None, author_role: str | None) -> str:
    """«rasp.dmami.ru» или «Староста Иванов И.»."""
    if source == SOURCE_RASP:
        return "rasp.dmami.ru"
    role = ROLE_LABEL.get(author_role or "", "Участник группы")
    return f"{role} {author_name}" if author_name else role


@dataclass
class Draft:
    """Изменение, о котором ещё не сообщили."""

    kind: ScheduleChangeKind
    lesson_date: date
    pair_number: int
    start_time: time
    subject: str
    entry_id: uuid.UUID | None = None
    before: dict[str, Any] = field(default_factory=dict)
    after: dict[str, Any] = field(default_factory=dict)


def snapshot(entry: ScheduleEntry, subject: str) -> dict[str, Any]:
    """Значения пары до изменения: после импорта объект уже перезаписан."""
    return {
        "subject": subject,
        "weekday": entry.weekday,
        "pair_number": entry.pair_number,
        "start_time": entry.start_time,
        "end_time": entry.end_time,
        "room": entry.room,
        "location": entry.location,
        "teacher": entry.teacher,
        "lesson_type": entry.lesson_type,
        "date_from": entry.date_from,
        "date_to": entry.date_to,
        "week_parity": entry.week_parity,
    }


def next_date(snap: dict[str, Any], today: date, days: int = WINDOW_DAYS) -> date | None:
    """Ближайший день в окне, когда пара проходит."""
    probe = SimpleNamespace(**snap)
    for offset in range(days):
        day = today + timedelta(days=offset)
        if entry_applies_on(probe, day):  # type: ignore[arg-type]
            return day
    return None


def _plain(value: Any) -> Any:
    if isinstance(value, time):
        return value.strftime("%H:%M")
    return value


def _place(snap: dict[str, Any]) -> dict[str, Any]:
    return {
        "date": next_date(snap, date.today()),
        "pair_number": snap["pair_number"],
        "start_time": _plain(snap["start_time"]),
        "room": snap.get("room"),
    }


def diff_import(
    old: dict[uuid.UUID, dict[str, Any]],
    new: dict[uuid.UUID, dict[str, Any]],
    today: date,
) -> list[Draft]:
    """Сравнить расписание до и после импорта. Ключи — id записей расписания."""
    drafts: list[Draft] = []
    removed: list[tuple[uuid.UUID, dict[str, Any], date]] = []
    added: list[tuple[uuid.UUID, dict[str, Any], date]] = []

    for entry_id, before in old.items():
        after = new.get(entry_id)
        if after is None:
            day = next_date(before, today)
            if day:
                removed.append((entry_id, before, day))
            continue
        changed = [f for f in TRACKED if before.get(f) != after.get(f)]
        day = next_date(after, today)
        if changed and day:
            drafts.append(
                Draft(
                    kind=ScheduleChangeKind.CHANGED,
                    lesson_date=day,
                    pair_number=after["pair_number"],
                    start_time=after["start_time"],
                    subject=after["subject"],
                    entry_id=entry_id,
                    before={f: _plain(before.get(f)) for f in changed},
                    after={f: _plain(after.get(f)) for f in changed},
                )
            )
    for entry_id, after in new.items():
        if entry_id not in old:
            day = next_date(after, today)
            if day:
                added.append((entry_id, after, day))

    # Убрали и добавили ту же дисциплину — это перенос
    for r in list(removed):
        same = next((a for a in added if a[1]["subject"] == r[1]["subject"]), None)
        if same is None:
            continue
        removed.remove(r)
        added.remove(same)
        before_place = {**_place(r[1]), "date": r[2].isoformat()}
        after_place = {**_place(same[1]), "date": same[2].isoformat()}
        drafts.append(
            Draft(
                kind=ScheduleChangeKind.MOVED,
                lesson_date=same[2],
                pair_number=same[1]["pair_number"],
                start_time=same[1]["start_time"],
                subject=same[1]["subject"],
                entry_id=same[0],
                before=before_place,
                after=after_place,
            )
        )
    for entry_id, snap, day in removed:
        drafts.append(
            Draft(
                kind=ScheduleChangeKind.REMOVED,
                lesson_date=day,
                pair_number=snap["pair_number"],
                start_time=snap["start_time"],
                subject=snap["subject"],
                entry_id=entry_id,
                before={"room": snap.get("room"), "teacher": snap.get("teacher")},
            )
        )
    for entry_id, snap, day in added:
        drafts.append(
            Draft(
                kind=ScheduleChangeKind.ADDED,
                lesson_date=day,
                pair_number=snap["pair_number"],
                start_time=snap["start_time"],
                subject=snap["subject"],
                entry_id=entry_id,
                after={"room": snap.get("room"), "teacher": snap.get("teacher")},
            )
        )
    drafts.sort(key=lambda d: (d.lesson_date, d.pair_number))
    return drafts


def override_draft(
    entry: ScheduleEntry,
    subject: str,
    override_type: str,
    value: str | None,
    target_date: date | None,
    today: date,
) -> Draft | None:
    """Изменение старосты для всей группы → черновик уведомления."""
    snap = snapshot(entry, subject)
    if target_date is not None:
        if not (today <= target_date < today + timedelta(days=WINDOW_DAYS)):
            return None
        day: date | None = target_date
    else:
        day = next_date(snap, today)
    if day is None:
        return None

    def make(kind: ScheduleChangeKind, before: dict[str, Any], after: dict[str, Any]) -> Draft:
        return Draft(
            kind=kind,
            lesson_date=day,
            pair_number=entry.pair_number,
            start_time=entry.start_time,
            subject=subject,
            entry_id=entry.id,
            before=before,
            after=after,
        )

    if override_type in ("cancel", "skip"):
        return make(ScheduleChangeKind.CANCELLED, {}, {})
    if override_type == "room":
        return make(ScheduleChangeKind.CHANGED, {"room": entry.room}, {"room": value})
    if override_type == "online":
        return make(ScheduleChangeKind.CHANGED, {}, {"format": "онлайн"})
    if override_type == "link":
        return make(ScheduleChangeKind.CHANGED, {}, {"link": value})
    if override_type == "add":
        try:
            payload = json.loads(value or "{}")
        except ValueError:
            payload = {}
        start = payload.get("start_time")
        return Draft(
            kind=ScheduleChangeKind.ADDED,
            lesson_date=day,
            pair_number=entry.pair_number,
            start_time=time.fromisoformat(start) if start else entry.start_time,
            subject=str(payload.get("subject") or subject),
            entry_id=None,
            after={"room": payload.get("room"), "teacher": payload.get("teacher")},
        )
    return None


def undo_draft(
    entry: ScheduleEntry,
    subject: str,
    override_type: str,
    value: str | None,
    target_date: date | None,
    today: date,
) -> Draft | None:
    """Изменение для группы удалили → что это значит для студентов."""
    draft = override_draft(entry, subject, override_type, value, target_date, today)
    if draft is None:
        return None
    if draft.kind == ScheduleChangeKind.CANCELLED:
        draft.kind = ScheduleChangeKind.RESTORED
    elif draft.kind == ScheduleChangeKind.ADDED:
        draft.kind = ScheduleChangeKind.REMOVED
        draft.before, draft.after = draft.after, {}
    elif "room" in draft.after:
        draft.before, draft.after = {"room": value}, {"room": entry.room}
    elif "format" in draft.after:
        draft.before, draft.after = {"format": "онлайн"}, {"format": "очно"}
    else:
        return None  # ссылку убрали — не повод писать всей группе
    return draft


def describe(change: Draft | ScheduleChange) -> str:
    """Одна строка: «Пн 21.12, 2 пара · Математика — отменена»."""
    day = change.lesson_date
    head = f"{WEEKDAYS[day.weekday()]} {day:%d.%m}, {change.pair_number} пара · {change.subject}"
    before, after = change.before or {}, change.after or {}
    kind = change.kind
    if kind == ScheduleChangeKind.CANCELLED:
        tail = "отменена"
    elif kind == ScheduleChangeKind.RESTORED:
        tail = "отмену сняли, пара будет"
    elif kind == ScheduleChangeKind.REMOVED:
        tail = "пары больше нет в расписании"
    elif kind == ScheduleChangeKind.ADDED:
        room = after.get("room")
        tail = "новая пара" + (f", ауд. {room}" if room else "")
    elif kind == ScheduleChangeKind.MOVED:
        was = date.fromisoformat(before["date"]) if before.get("date") else None
        was_text = (
            f"{WEEKDAYS[was.weekday()]} {was:%d.%m}, {before.get('pair_number')} пара"
            if was
            else ""
        )
        tail = f"перенесена с {was_text}" if was_text else "перенесена"
    else:
        parts = []
        for key, new_value in after.items():
            name = FIELD_NAMES.get(key, key)
            old_value = before.get(key)
            if key == "link":
                parts.append("новая ссылка на занятие")
            elif old_value:
                parts.append(f"{name}: {old_value} → {new_value or '—'}")
            else:
                parts.append(f"{name}: {new_value or '—'}")
        tail = "; ".join(parts) or "изменена"
    return f"{head} — {tail}"


def render(drafts: list[Draft], *, html: bool, source: str = "") -> str:
    lines = [describe(d) for d in drafts[:MAX_LINES]]
    if html:
        lines = [escape(line) for line in lines]
    rest = len(drafts) - MAX_LINES
    if rest > 0:
        lines.append(f"и ещё {rest}")
    bullet = "• "
    body = "\n".join(bullet + line for line in lines)
    if html:
        tail = f"\n<i>Источник: {escape(source)}</i>" if source else ""
        return f"<b>{TITLE}</b>\n{body}{tail}"
    return f"{body}\nИсточник: {source}" if source else body


async def recipients(
    session: AsyncSession, group_id: uuid.UUID, exclude: uuid.UUID | None = None
) -> list[uuid.UUID]:
    """Подтверждённые участники группы, у которых включены уведомления об изменениях."""
    from src.core.services import notify_prefs as np

    members = [
        uid
        for uid in (
            await session.execute(
                select(Student.user_id).where(Student.group_id == group_id, Student.verified)
            )
        ).scalars()
        if uid != exclude
    ]
    if not members:
        return []
    saved = (
        await session.execute(
            select(NotificationPreference.user_id, NotificationPreference.enabled).where(
                NotificationPreference.user_id.in_(members),
                NotificationPreference.type == NotificationType.SCHEDULE_CHANGE,
            )
        )
    ).all()
    allowed = np.enabled_users(
        members, [(u, e) for u, e in saved], NotificationType.SCHEDULE_CHANGE
    )
    return [uid for uid in members if uid in allowed]


@dataclass
class Pending:
    """Что отправить в Telegram после commit."""

    user_ids: list[uuid.UUID]
    text: str
    urgent: bool  # пара сегодня — не ждём перемены и тихих часов


async def record(
    session: AsyncSession,
    group_id: uuid.UUID,
    drafts: list[Draft],
    *,
    author: Author | None = None,
) -> Pending | None:
    """Записать изменения и уведомления на сайте в текущую транзакцию.

    Без автора — изменение пришло с rasp.dmami.ru.

    Возвращает, что разослать в Telegram после commit (send_pending).
    """
    if not drafts:
        return None
    source = SOURCE_GROUP if author else SOURCE_RASP
    label = source_label(source, author.name if author else None, author.role if author else None)
    for d in drafts:
        session.add(
            ScheduleChange(
                group_id=group_id,
                entry_id=d.entry_id,
                kind=d.kind,
                source=source,
                author_id=author.id if author else None,
                author_name=author.name if author else None,
                author_role=author.role if author else None,
                lesson_date=d.lesson_date,
                pair_number=d.pair_number,
                start_time=d.start_time,
                subject=d.subject,
                before=d.before,
                after=d.after,
            )
        )
    users = await recipients(session, group_id, exclude=author.id if author else None)
    message = render(drafts, html=False, source=label)
    for uid in users:
        session.add(
            Notification(
                user_id=uid,
                type=NotificationType.SCHEDULE_CHANGE,
                title=TITLE,
                message=message,
            )
        )
    logger.info(
        "Schedule changes recorded",
        extra={"group_id": str(group_id), "changes": len(drafts), "recipients": len(users)},
    )
    if not users:
        return None
    today = date.today()
    return Pending(
        user_ids=users,
        text=render(drafts, html=True, source=label),
        urgent=any(d.lesson_date == today for d in drafts),
    )


_background: set[asyncio.Task[None]] = set()


async def _deliver(pending: Pending) -> None:
    from src.core.services.queue import telegram_notify
    from src.shared.database import async_session_maker

    gate = asyncio.Semaphore(10)

    async def one(uid: uuid.UUID) -> None:
        async with gate, async_session_maker() as session:
            await telegram_notify(session, uid, pending.text, [], defer=not pending.urgent)

    await asyncio.gather(*(one(uid) for uid in pending.user_ids))


def send_pending(pending: Pending | None) -> None:
    """Разослать в фоне: синхронизация и ответ API не ждут Telegram."""
    if pending is None:
        return
    task = asyncio.create_task(_deliver(pending))
    _background.add(task)
    task.add_done_callback(_background.discard)
