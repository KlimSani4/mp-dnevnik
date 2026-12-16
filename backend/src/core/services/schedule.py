"""Schedule service."""

from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from redis.asyncio import Redis as _Redis

from src.core.academic import AcademicTerm, term_for
from src.core.models.schedule import (
    OverrideScope,
    OverrideType,
    ScheduleChange,
    ScheduleOverride,
    Subject,
)
from src.core.repositories.group import GroupRepository, StudentRepository
from src.core.repositories.schedule import (
    ScheduleChangeRepository,
    ScheduleEntryRepository,
    ScheduleOverrideRepository,
    SubjectRepository,
    entry_applies_on,
)
from src.core.schemas.schedule import (
    DayScheduleResponse,
    ScheduleChangeBrief,
    ScheduleChangeResponse,
    ScheduleEntryWithSubject,
    SubjectResponse,
)
from src.core.services import schedule_changes as changes
from src.core.session import has_session_marker, normalize_session_item
from src.core.subgroups import split_subgroup
from src.integrations.rasp_parser import fetch_group_schedule, fetch_session_schedule
from src.shared.exceptions import AuthorizationError, NotFoundError

logger = logging.getLogger(__name__)


def _hidden(overrides: list[ScheduleOverride]) -> bool:
    """Пару не показываем: скрыта (SKIP) или отменена лично. Отмену старостой для группы
    показываем зачёркнутой — студент должен увидеть, что пары не будет (#41)."""
    return any(
        o.override_type == OverrideType.SKIP
        or (o.override_type == OverrideType.CANCEL and o.scope != OverrideScope.GROUP)
        for o in overrides
    )


SCHEDULE_CACHE_TTL = 3600  # 1 hour


def moscow_today() -> date:
    from datetime import UTC, datetime, timedelta

    return (datetime.now(UTC) + timedelta(hours=3)).date()


def mark_semester(subject: Subject, term: AcademicTerm | None) -> None:
    """Запомнить, что предмет идёт в этом семестре (#165): история для фильтров."""
    if term is None:
        return
    if subject.first_semester is None or term.semester < subject.first_semester:
        subject.first_semester = term.semester
    if subject.last_semester is None or term.semester > subject.last_semester:
        subject.last_semester = term.semester


# Хвост периода в расписании иногда заходит на первые дни следующего семестра
# (сессия, «по 03.02»): последнюю дату сдвигаем, чтобы не цеплять его (#170).
PERIOD_TAIL = timedelta(days=14)


def lesson_terms(
    group_code: str, date_from: date | None, date_to: date | None
) -> list[AcademicTerm | None]:
    """Семестры, в которые идёт пара: по её периоду, а не по дню импорта (#170)."""
    if date_from is None and date_to is None:
        return [term_for(group_code, moscow_today())]
    start = date_from or date_to
    assert start is not None
    end = max(start, (date_to or start) - PERIOD_TAIL)
    return [term_for(group_code, start), term_for(group_code, end)]


class ScheduleService:
    """Schedule management service."""

    def __init__(self, session: AsyncSession, redis: _Redis | None = None) -> None:
        self.session = session
        self.redis = redis
        self.group_repo = GroupRepository(session)
        self.student_repo = StudentRepository(session)
        self.subject_repo = SubjectRepository(session)
        self.entry_repo = ScheduleEntryRepository(session)
        self.override_repo = ScheduleOverrideRepository(session)
        self.change_repo = ScheduleChangeRepository(session)
        # Вариант по подгруппе → базовый предмет, чтобы отмечать семестр и у него
        self._parents: dict[uuid.UUID, Subject] = {}

    async def get_day_schedule(
        self,
        group_code: str,
        target_date: date,
        *,
        user_id: uuid.UUID | None = None,
        auto_import: bool = True,
    ) -> DayScheduleResponse:
        """Get schedule for a specific day with overrides applied."""
        group = await self.group_repo.get_by_code(group_code)
        if not group:
            raise NotFoundError(f"Group {group_code} not found")

        # Get base entries
        entries = await self.entry_repo.get_day_schedule(group.id, target_date)

        # Автоимпорт с rasp.dmami.ru — только если у группы вообще нет расписания.
        # Раньше он срабатывал на любой день без пар (каждое воскресенье, каждый свободный
        # день в неделе), и параллельные запросы недели запускали несколько импортов
        # одновременно — так в базе появлялись дубли пар и предметов (#139).
        if not entries and auto_import and not await self.entry_repo.has_entries(group.id):
            try:
                schedule_data = await fetch_group_schedule(group_code)
                if schedule_data:
                    await self.import_schedule(group_code, schedule_data)
                    entries = await self.entry_repo.get_day_schedule(group.id, target_date)
            except Exception:
                logger.exception(
                    "Failed to auto-import schedule",
                    extra={"group_code": group_code},
                )

        # Get student for personal overrides
        student_id: uuid.UUID | None = None
        if user_id:
            students = await self.student_repo.get_user_students(user_id)
            for s in students:
                if s.group_id == group.id:
                    student_id = s.id
                    break

        day_changes = await self._changes_between(group.id, target_date, target_date)

        # Apply overrides
        result_entries = []
        for entry in entries:
            overrides = await self.override_repo.get_entry_overrides(
                entry.id,
                target_date=target_date,
                student_id=student_id,
            )

            if _hidden(overrides):
                continue
            result_entries.append(
                self._present(entry, overrides, day_changes.get((entry.id, target_date)))
            )

        # Include ADD overrides (custom events) as synthetic entries
        add_overrides = await self.override_repo.get_add_overrides_for_date(
            group.id,
            target_date,
            author_id=user_id,
        )
        for override in add_overrides:
            synthetic = self._synthetic_entry_from_add_override(override)
            if synthetic:
                result_entries.append(synthetic)

        # Sort by pair_number / start_time
        result_entries.sort(key=lambda e: (e.pair_number, e.start_time))

        return DayScheduleResponse(
            schedule_date=target_date,
            weekday=target_date.isoweekday(),
            entries=result_entries,
        )

    def _synthetic_entry_from_add_override(
        self,
        override: ScheduleOverride,
    ) -> ScheduleEntryWithSubject | None:
        """Build a synthetic ScheduleEntryWithSubject from an ADD override's value JSON."""
        import json

        if not override.value:
            return None

        try:
            data: dict[str, Any] = json.loads(override.value)
        except (json.JSONDecodeError, TypeError):
            return None

        subject_name = data.get("subject") or "Пользовательское занятие"
        start_str = data.get("start_time", "00:00")
        end_str = data.get("end_time", "00:00")

        try:
            start = time.fromisoformat(start_str)
            end = time.fromisoformat(end_str)
        except ValueError:
            return None

        # Номер пары по времени начала: последняя пара, начавшаяся не позже события.
        # Раньше событие не ко времени пары («встретить маму» в 18:00) получало номер 9,
        # схема разрешает 1–7 — и весь день расписания падал с ошибкой (#162).
        pair_starts = [
            time(9, 0),
            time(10, 40),
            time(12, 20),
            time(14, 30),
            time(16, 10),
            time(17, 50),
            time(19, 30),
        ]
        pair_number = max(1, sum(1 for ps in pair_starts if ps <= start))

        subject = SubjectResponse(
            id=override.id,
            name=subject_name,
            short_name=data.get("short_name") or subject_name[:16],
            group_id=None,
            is_custom=True,
        )

        return ScheduleEntryWithSubject(
            id=override.id,
            group_id=override.entry_id,  # placeholder — entry_id is the anchor entry
            subject_id=override.id,
            weekday=override.date.isoweekday() if override.date else 0,
            pair_number=pair_number,
            start_time=start,
            end_time=end,
            location=data.get("location"),
            room=data.get("room"),
            teacher=data.get("teacher"),
            lesson_type=data.get("lesson_type") or "custom",
            week_parity=None,
            external_link=data.get("external_link"),
            date_from=override.date,
            date_to=override.date,
            created_at=override.created_at,
            updated_at=override.created_at,
            subject=subject,
        )

    async def _changes_between(
        self, group_id: uuid.UUID, start: date, end: date
    ) -> dict[tuple[uuid.UUID, date], ScheduleChange]:
        """Свежие изменения пар группы за период: (пара, день) → последнее изменение."""
        since = datetime.now(tz=UTC) - timedelta(days=changes.WINDOW_DAYS)
        return await self.change_repo.between(group_id, start, end, since=since)

    @staticmethod
    def _present(
        entry: Any, overrides: list[ScheduleOverride], change: ScheduleChange | None
    ) -> ScheduleEntryWithSubject:
        item = ScheduleEntryWithSubject.model_validate(entry)
        if any(
            o.override_type == OverrideType.CANCEL and o.scope == OverrideScope.GROUP
            for o in overrides
        ):
            item.is_cancelled = True
        if change is not None:
            item.change = ScheduleChangeBrief(
                kind=change.kind.value,
                text=changes.describe(change),
                source_label=changes.source_label(
                    change.source, change.author_name, change.author_role
                ),
                before=change.before or {},
                after=change.after or {},
            )
        return item

    async def get_changes(self, group_code: str, days: int = 7) -> list[ScheduleChangeResponse]:
        """Изменения на ближайшие дни — для предупреждения на главной (#41)."""
        group = await self.group_repo.get_by_code(group_code)
        if not group:
            raise NotFoundError(f"Group {group_code} not found")
        today = date.today()
        since = datetime.now(tz=UTC) - timedelta(days=changes.WINDOW_DAYS)
        rows = await self.change_repo.feed(
            group.id, today, today + timedelta(days=days - 1), since=since
        )
        return [self._change_response(c) for c in rows]

    @staticmethod
    def _change_response(c: ScheduleChange) -> ScheduleChangeResponse:
        return ScheduleChangeResponse.model_validate(c).model_copy(
            update={
                "text": changes.describe(c),
                "kind": c.kind.value,
                "source_label": changes.source_label(c.source, c.author_name, c.author_role),
            }
        )

    async def get_history(
        self, group_code: str, user_id: uuid.UUID, *, limit: int = 50, offset: int = 0
    ) -> list[ScheduleChangeResponse]:
        """История изменений расписания группы: что, когда и кто (#41).

        Видят участники группы и модераторы: в истории имена людей.
        """
        group = await self.group_repo.get_by_code(group_code)
        if not group:
            raise NotFoundError(f"Group {group_code} not found")
        students = await self.student_repo.get_user_students(user_id)
        if not any(s.group_id == group.id for s in students):
            from src.core.models.user import User

            user = await self.session.get(User, user_id)
            if not (user and user.is_moderator):
                raise AuthorizationError("Not a member of this group")
        rows = await self.change_repo.history(group.id, limit=limit, offset=offset)
        return [self._change_response(c) for c in rows]

    async def get_group_schedule(
        self,
        group_code: str,
    ) -> list[ScheduleEntryWithSubject]:
        """Get full week schedule for a group."""
        group = await self.group_repo.get_by_code(group_code)
        if not group:
            raise NotFoundError(f"Group {group_code} not found")

        entries = await self.entry_repo.get_group_schedule(group.id, with_subject=True)

        return [ScheduleEntryWithSubject.model_validate(e) for e in entries]

    async def _lock_group_import(self, group_id: uuid.UUID) -> None:
        """Импорт расписания группы — строго по одному (#139).

        Транзакционная advisory-блокировка PostgreSQL: второй импорт той же группы ждёт,
        пока первый закоммитит, и видит уже созданные записи. Без неё синхронизация,
        автоимпорт и импорт из бота могли одновременно создать одни и те же пары
        и предметы. Снимается сама при commit или rollback.
        """
        if self.session.get_bind().dialect.name != "postgresql":
            return
        await self.session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
            {"key": f"schedule-import:{group_id}"},
        )

    async def _subject_for(self, name: str, short_name: str | None, group_id: uuid.UUID) -> Subject:
        """Предмет пары. Вариант по подгруппе («… 1 п/г») привязывается к базовому:
        в «Предметах» он один, в расписании остаётся вариант (#170)."""
        subject = await self.subject_repo.get_or_create(
            name=name, short_name=short_name, group_id=group_id
        )
        base, sub = split_subgroup(name)
        if sub is None or subject.id in self._parents:
            return subject
        parent: Subject | None
        if subject.parent_id is None:
            parent = await self.subject_repo.get_or_create(name=base, group_id=group_id)
            subject.parent_id = parent.id
        else:
            parent = await self.session.get(Subject, subject.parent_id)
        if parent is not None:
            self._parents[subject.id] = parent
        return subject

    def _mark(self, subject: Subject, term: AcademicTerm | None) -> None:
        mark_semester(subject, term)
        parent = self._parents.get(subject.id)
        if parent is not None:
            mark_semester(parent, term)

    async def import_schedule(
        self,
        group_code: str,
        schedule_data: list[dict[str, Any]],
    ) -> int:
        """Import schedule from parser data. Returns number of entries created."""
        group = await self.group_repo.get_by_code(group_code)
        if not group:
            raise NotFoundError(f"Group {group_code} not found")

        await self._lock_group_import(group.id)

        # Upsert с сохранением id записей (к ним привязаны переопределения).
        # В одной ячейке (день, пара, предмет) у rasp бывает несколько записей с разными
        # периодами: «до 01.11 в ав1209», «с 02.11 в ав5108». Раньше ключ был без периода,
        # обе записи обновляли одну строку, а вторая строка оставалась навсегда с тем же
        # периодом — пара в расписании и в уведомлениях дублировалась (#135).
        existing_entries = await self.entry_repo.get_group_schedule(group.id, with_subject=True)
        candidates: dict[tuple[int, int, str], list[Any]] = defaultdict(list)
        # Как было до импорта — чтобы сообщить группе, что изменилось (#41)
        before: dict[uuid.UUID, dict[str, Any]] = {}
        for e in existing_entries:
            if has_session_marker(e):
                continue  # exams/consultations are managed by import_session_schedule
            name = e.subject.name if e.subject else ""
            candidates[(e.weekday, e.pair_number, name)].append(e)
            before[e.id] = changes.snapshot(e, name)
        after: dict[uuid.UUID, dict[str, Any]] = {}

        parsed: list[dict[str, Any]] = []
        for item in schedule_data:
            parsed.append(
                {
                    **item,
                    "base_key": (item["weekday"], item["pair_number"], item["subject"]),
                    "start": time.fromisoformat(item["start_time"]),
                    "end": time.fromisoformat(item["end_time"]),
                    "date_from": date.fromisoformat(item["date_from"])
                    if item.get("date_from")
                    else None,
                    "date_to": date.fromisoformat(item["date_to"]) if item.get("date_to") else None,
                }
            )

        # Сопоставление: сначала точное совпадение периода и чётности, затем любая свободная
        # запись той же ячейки. Каждая существующая запись используется не больше одного раза.
        matched: dict[int, Any] = {}
        used: set[uuid.UUID] = set()
        for exact in (True, False):
            for i, item in enumerate(parsed):
                if i in matched:
                    continue
                for e in candidates.get(item["base_key"], []):
                    if e.id in used:
                        continue
                    if exact and (e.date_from, e.date_to, e.week_parity) != (
                        item["date_from"],
                        item["date_to"],
                        item.get("week_parity"),
                    ):
                        continue
                    matched[i] = e
                    used.add(e.id)
                    break

        count = 0
        for i, item in enumerate(parsed):
            subject = await self._subject_for(item["subject"], item.get("short_name"), group.id)
            for term in lesson_terms(group.code, item["date_from"], item["date_to"]):
                self._mark(subject, term)
            fields: dict[str, Any] = {
                "subject_id": subject.id,
                "start_time": item["start"],
                "end_time": item["end"],
                "location": item.get("location"),
                "room": item.get("room"),
                "teacher": item.get("teacher"),
                "lesson_type": item.get("lesson_type"),
                "date_from": item["date_from"],
                "date_to": item["date_to"],
                "week_parity": item.get("week_parity"),
                "external_link": item.get("external_link"),
                "raw_data": item.get("raw_data", {}),
            }
            existing = matched.get(i)
            if existing:
                # Update in place — keep same ID
                for name, value in fields.items():
                    setattr(existing, name, value)
                entry = existing
            else:
                entry = await self.entry_repo.create(
                    group_id=group.id,
                    weekday=item["weekday"],
                    pair_number=item["pair_number"],
                    **fields,
                )
            after[entry.id] = changes.snapshot(entry, item["subject"])
            count += 1

        # Записи, которых больше нет в источнике, и лишние дубли прошлых импортов
        for entries in candidates.values():
            for entry in entries:
                if entry.id not in used:
                    await self.entry_repo.delete(entry)

        # Первый импорт группы — это не изменение, о нём не сообщаем
        pending = None
        if before:
            drafts = changes.diff_import(before, after, date.today())
            pending = await self.change_repo.record(group.id, drafts)

        await self.session.commit()
        changes.send_pending(pending)

        # Invalidate cache
        if self.redis:
            await self.redis.delete(f"schedule:{group_code}")

        logger.info(
            "Schedule imported",
            extra={"group_code": group_code, "entries_count": count},
        )

        return count

    async def import_session_schedule(
        self,
        group_code: str,
        items: list[dict[str, Any]],
    ) -> int:
        """Import session schedule (exams, consultations). Returns number of entries saved.

        Items are stored as ordinary schedule entries on a single date, marked with
        raw_data["kind"] == "session". Only such entries are updated or removed here,
        so regular lessons are never touched (and import_schedule never touches these).
        """
        group = await self.group_repo.get_by_code(group_code)
        if not group:
            raise NotFoundError(f"Group {group_code} not found")

        await self._lock_group_import(group.id)

        existing_entries = await self.entry_repo.get_group_schedule(group.id, with_subject=True)
        existing_map: dict[tuple[date, int, str, str], Any] = {}
        for e in existing_entries:
            if not has_session_marker(e) or e.date_from is None:
                continue
            key = (
                e.date_from,
                e.pair_number,
                e.subject.name if e.subject else "",
                e.lesson_type or "",
            )
            existing_map[key] = e

        seen_keys: set[tuple[date, int, str, str]] = set()
        count = 0
        skipped = 0
        for raw_item in items:
            item = normalize_session_item(raw_item)
            if item is None:
                skipped += 1
                continue

            subject = await self._subject_for(item["subject"], item["short_name"], group.id)
            self._mark(subject, term_for(group.code, item["date"]))

            key = (item["date"], item["pair_number"], item["subject"], item["lesson_type"])
            seen_keys.add(key)

            existing = existing_map.get(key)
            if existing:
                existing.subject_id = subject.id
                existing.weekday = item["weekday"]
                existing.start_time = item["start_time"]
                existing.end_time = item["end_time"]
                existing.location = item["location"]
                existing.room = item["room"]
                existing.teacher = item["teacher"]
                existing.external_link = item["external_link"]
                existing.raw_data = item["raw_data"]
                count += 1
                continue

            await self.entry_repo.create(
                group_id=group.id,
                subject_id=subject.id,
                weekday=item["weekday"],
                pair_number=item["pair_number"],
                start_time=item["start_time"],
                end_time=item["end_time"],
                location=item["location"],
                room=item["room"],
                teacher=item["teacher"],
                lesson_type=item["lesson_type"],
                date_from=item["date"],
                date_to=item["date"],
                week_parity=None,
                external_link=item["external_link"],
                raw_data=item["raw_data"],
            )
            count += 1

        # Remove session entries that are no longer in the source
        for key, entry in existing_map.items():
            if key not in seen_keys:
                await self.entry_repo.delete(entry)

        await self.session.commit()

        if self.redis:
            await self.redis.delete(f"schedule:{group_code}")

        logger.info(
            "Session schedule imported",
            extra={"group_code": group_code, "entries_count": count, "skipped": skipped},
        )

        return count

    async def sync_session_schedule(self, group_code: str) -> int | None:
        """Подтянуть расписание сессии с rasp.dmami.ru и сохранить его.

        Возвращает число сохранённых записей, а если сайт ничего не отдал (нет сессии,
        группа не найдена, ответ не удалось разобрать) — None. В этом случае уже
        сохранённая сессия остаётся как есть: пустой список в `import_session_schedule`
        удалил бы все её записи.
        """
        items = await fetch_session_schedule(group_code)
        if not items:
            logger.info("No session schedule on rasp", extra={"group_code": group_code})
            return None

        # Ни одной пригодной записи — тоже «не нашлось»: не трогаем сохранённое
        if not any(normalize_session_item(item) for item in items):
            logger.warning(
                "Session schedule has no usable lessons",
                extra={"group_code": group_code, "items": len(items)},
            )
            return None

        return await self.import_session_schedule(group_code, items)

    async def create_override(
        self,
        entry_id: uuid.UUID,
        *,
        scope: OverrideScope,
        override_type: OverrideType,
        value: str | None = None,
        target_date: date | None = None,  # если не указа - применяется ко всем датам этой пары
        author_id: uuid.UUID,
    ) -> ScheduleOverride:
        """Create schedule override.
        Личное переопределение (PERSONAL) привязывается к студенту автора в группе занятия
        (`student_id`): по нему оно отбирается при чтении расписания.
        Групповое (GROUP) хранится без студента и видно всей группе.
        """
        entry = await self.entry_repo.get(entry_id)
        if not entry:
            raise NotFoundError("Schedule entry not found")

        # Check permissions — only starosta can create group SKIP/CANCEL overrides;
        # any group member can share ADD overrides (custom events) with the group
        students = await self.student_repo.get_user_students(author_id)
        group_student = next((s for s in students if s.group_id == entry.group_id), None)
        student_id: uuid.UUID | None = None
        if scope == OverrideScope.GROUP and override_type not in (OverrideType.ADD,):
            if not group_student or group_student.role == "student":
                raise AuthorizationError("Only starosta can create group overrides")
        elif scope == OverrideScope.PERSONAL:
            if group_student is None:
                raise AuthorizationError("Only group members can create personal overrides")
            student_id = group_student.id

        override = await self.override_repo.create(
            entry_id=entry_id,
            scope=scope,
            override_type=override_type,
            value=value,
            date=target_date,
            author_id=author_id,
            student_id=student_id,
        )

        # Изменение для всей группы — сообщить остальным (#41)
        pending = None
        if scope == OverrideScope.GROUP:
            subject = await self.subject_repo.get(entry.subject_id)
            draft = changes.override_draft(
                entry,
                subject.name if subject else "",
                override_type.value,
                value,
                target_date,
                date.today(),
            )
            if draft:
                pending = await self.change_repo.record(
                    entry.group_id, [draft], author_id=author_id
                )

        await self.session.commit()
        changes.send_pending(pending)
        return override

    async def get_user_overrides(self, user_id: uuid.UUID) -> list[ScheduleOverride]:
        """Get all overrides created by a user."""
        return await self.override_repo.get_by_author(user_id)

    async def delete_override(
        self,
        override_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> None:
        """Delete schedule override."""
        override = await self.override_repo.get(override_id)
        if not override:
            raise NotFoundError("Override not found")

        # Check permissions
        if override.author_id != user_id:
            raise AuthorizationError("Can only delete own overrides")

        # Убрали изменение для всей группы — сообщить остальным (#41)
        pending = None
        if override.scope == OverrideScope.GROUP:
            entry = await self.entry_repo.get(override.entry_id)
            subject = await self.subject_repo.get(entry.subject_id) if entry else None
            draft = (
                changes.undo_draft(
                    entry,
                    subject.name if subject else "",
                    override.override_type.value,
                    override.value,
                    override.date,
                    date.today(),
                )
                if entry
                else None
            )
            if draft and entry:
                pending = await self.change_repo.record(entry.group_id, [draft], author_id=user_id)

        await self.override_repo.delete(override)
        await self.session.commit()
        changes.send_pending(pending)

    async def get_week_schedule(
        self,
        group_code: str,
        start_date: date | None = None,
        *,
        user_id: uuid.UUID | None = None,
    ) -> list[DayScheduleResponse]:
        """Get schedule for a week (Mon-Sat).

        a fixed number of queries to the database instead of queries
        for each lesson of each day.
        """
        return await self.get_schedule_range(
            group_code,
            start_date,
            1,
            user_id=user_id,
            auto_import=True,
        )

    async def get_schedule_range(
        self,
        group_code: str,
        start_date: date | None = None,
        weeks: int = 1,
        *,
        user_id: uuid.UUID | None = None,
        auto_import: bool = False,
    ) -> list[DayScheduleResponse]:
        if start_date is None:
            start_date = date.today()
        monday = start_date - timedelta(days=start_date.weekday())
        last_day = monday + timedelta(weeks=weeks, days=-1)

        group = await self.group_repo.get_by_code(group_code)
        if not group:
            raise NotFoundError(f"Group {group_code} not found")

        student_id: uuid.UUID | None = None
        if user_id:
            students = await self.student_repo.get_user_students(user_id)
            for s in students:
                if s.group_id == group.id:
                    student_id = s.id
                    break

        entries = await self.entry_repo.get_group_schedule(group.id, with_subject=True)

        # У группы ещё нет расписания в БД: один раз тянем его с rasp.dmami.ru
        if not entries and auto_import:
            try:
                schedule_data = await fetch_group_schedule(group_code)
                if schedule_data:
                    await self.import_schedule(group_code, schedule_data)
                    entries = await self.entry_repo.get_group_schedule(group.id, with_subject=True)
            except Exception:
                logger.exception(
                    "Failed to auto-import schedule",
                    extra={"group_code": group_code},
                )

        overrides = await self.override_repo.get_overrides_for_entries(
            [e.id for e in entries],
            start=monday,
            end=last_day,
            student_id=student_id,
        )
        overrides_by_entry: dict[uuid.UUID, list[ScheduleOverride]] = defaultdict(list)
        for override in overrides:
            overrides_by_entry[override.entry_id].append(override)
        add_overrides = await self.override_repo.get_add_overrides_between(
            group.id,
            monday,
            last_day,
            author_id=user_id,
        )
        range_changes = await self._changes_between(group.id, monday, last_day)

        days: list[DayScheduleResponse] = []
        for week in range(weeks):
            for offset in range(6):  # Mon-Sat
                day = monday + timedelta(weeks=week, days=offset)

                day_entries: list[ScheduleEntryWithSubject] = []
                for entry in entries:
                    if not entry_applies_on(entry, day):
                        continue
                    todays = [
                        o
                        for o in overrides_by_entry.get(entry.id, [])
                        if o.date is None or o.date == day
                    ]
                    if not _hidden(todays):
                        day_entries.append(
                            self._present(entry, todays, range_changes.get((entry.id, day)))
                        )

                for override in add_overrides:
                    if override.date is None or override.date == day:
                        synthetic = self._synthetic_entry_from_add_override(override)
                        if synthetic:
                            day_entries.append(synthetic)

                day_entries.sort(key=lambda e: (e.pair_number, e.start_time))
                days.append(
                    DayScheduleResponse(
                        schedule_date=day,
                        weekday=day.isoweekday(),
                        entries=day_entries,
                    )
                )

        return days
