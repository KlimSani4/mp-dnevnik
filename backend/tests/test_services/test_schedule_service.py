"""Schedule service unit tests."""

import uuid
from datetime import UTC, date, datetime, time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.models.group import Group, Student, StudentRole
from src.core.models.schedule import (
    OverrideScope,
    OverrideType,
    ScheduleEntry,
    Subject,
)
from src.core.services.schedule import ScheduleService
from src.shared.exceptions import AuthorizationError, NotFoundError

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _make_group(code: str = "231-329") -> Group:
    g = Group()
    g.id = _uuid()
    g.code = code
    g.name = code
    g.owner_id = _uuid()
    g.settings = {}
    g.created_at = datetime.now(tz=UTC)
    g.updated_at = datetime.now(tz=UTC)
    return g


def _make_subject(group_id: uuid.UUID) -> Subject:
    s = Subject()
    s.id = _uuid()
    s.name = "Математика"
    s.short_name = "Мат"
    s.group_id = group_id
    s.is_custom = False
    return s


def _make_entry(group: Group, subject: Subject, weekday: int = 1) -> ScheduleEntry:
    e = ScheduleEntry()
    e.id = _uuid()
    e.group_id = group.id
    e.subject_id = subject.id
    e.subject = subject
    e.weekday = weekday
    e.pair_number = 1
    e.start_time = time(9, 0)
    e.end_time = time(10, 30)
    e.location = "Корпус А"
    e.room = "101"
    e.teacher = "Иванов И.И."
    e.lesson_type = "Лекция"
    e.date_from = None
    e.date_to = None
    e.week_parity = None
    e.external_link = None
    e.raw_data = {}
    e.created_at = datetime.now(tz=UTC)
    e.updated_at = datetime.now(tz=UTC)
    return e


def _make_student(
    user_id: uuid.UUID, group_id: uuid.UUID, role: StudentRole = StudentRole.STUDENT
) -> Student:
    s = Student()
    s.id = _uuid()
    s.user_id = user_id
    s.group_id = group_id
    s.role = role
    s.verified = True
    s.created_at = datetime.now(tz=UTC)
    s.updated_at = datetime.now(tz=UTC)
    return s


def _make_service(session: MagicMock, redis: MagicMock | None = None) -> ScheduleService:
    svc = ScheduleService(session, redis)
    svc.group_repo = AsyncMock()
    svc.student_repo = AsyncMock()
    svc.subject_repo = AsyncMock()
    svc.entry_repo = AsyncMock()
    svc.override_repo = AsyncMock()
    svc.change_repo = AsyncMock()
    svc.change_repo.between.return_value = {}
    svc.change_repo.record.return_value = None
    return svc


# ---------------------------------------------------------------------------
# import_schedule
# ---------------------------------------------------------------------------


class TestImportSchedule:
    @pytest.mark.asyncio
    async def test_creates_entries(self) -> None:
        session = MagicMock()
        session.commit = AsyncMock()
        svc = _make_service(session)

        group = _make_group("231-329")
        subject = _make_subject(group.id)

        svc.group_repo.get_by_code = AsyncMock(return_value=group)
        svc.entry_repo.get_group_schedule = AsyncMock(return_value=[])
        svc.subject_repo.get_or_create = AsyncMock(return_value=subject)
        svc.entry_repo.create = AsyncMock()

        schedule_data = [
            {
                "subject": "Математика",
                "weekday": 1,
                "pair_number": 1,
                "start_time": "09:00:00",
                "end_time": "10:30:00",
            },
            {
                "subject": "Физика",
                "weekday": 2,
                "pair_number": 2,
                "start_time": "11:00:00",
                "end_time": "12:30:00",
            },
        ]

        count = await svc.import_schedule("231-329", schedule_data)

        assert count == 2
        assert svc.entry_repo.create.await_count == 2
        svc.entry_repo.get_group_schedule.assert_awaited_once()
        svc.entry_repo.delete.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_invalidates_redis_cache(self) -> None:
        session = MagicMock()
        session.commit = AsyncMock()
        redis = AsyncMock()
        svc = _make_service(session, redis)

        group = _make_group("231-329")
        subject = _make_subject(group.id)

        svc.group_repo.get_by_code = AsyncMock(return_value=group)
        svc.entry_repo.delete_group_schedule = AsyncMock()
        svc.subject_repo.get_or_create = AsyncMock(return_value=subject)
        svc.entry_repo.create = AsyncMock()

        await svc.import_schedule(
            "231-329",
            [
                {
                    "subject": "Математика",
                    "weekday": 1,
                    "pair_number": 1,
                    "start_time": "09:00:00",
                    "end_time": "10:30:00",
                }
            ],
        )

        redis.delete.assert_awaited_once_with("schedule:231-329")

    @pytest.mark.asyncio
    async def test_group_not_found_raises(self) -> None:
        session = MagicMock()
        svc = _make_service(session)

        svc.group_repo.get_by_code = AsyncMock(return_value=None)

        with pytest.raises(NotFoundError):
            await svc.import_schedule("999-ZZZ", [])

    @pytest.mark.asyncio
    async def test_handles_optional_fields(self) -> None:
        session = MagicMock()
        session.commit = AsyncMock()
        svc = _make_service(session)

        group = _make_group()
        subject = _make_subject(group.id)

        svc.group_repo.get_by_code = AsyncMock(return_value=group)
        svc.entry_repo.delete_group_schedule = AsyncMock()
        svc.subject_repo.get_or_create = AsyncMock(return_value=subject)
        svc.entry_repo.create = AsyncMock()

        item = {
            "subject": "ДМиТИ",
            "weekday": 3,
            "pair_number": 3,
            "start_time": "12:10:00",
            "end_time": "13:40:00",
            "room": "204",
            "teacher": "Петров П.П.",
            "lesson_type": "Практика",
            "date_from": "2025-09-01",
            "date_to": "2026-01-15",
            "week_parity": "odd",
        }

        count = await svc.import_schedule("231-329", [item])
        assert count == 1

        call_kwargs = svc.entry_repo.create.call_args.kwargs
        assert call_kwargs["room"] == "204"
        assert call_kwargs["week_parity"] == "odd"


# ---------------------------------------------------------------------------
# get_day_schedule
# ---------------------------------------------------------------------------


class TestGetDaySchedule:
    @pytest.mark.asyncio
    async def test_returns_entries(self) -> None:
        session = MagicMock()
        svc = _make_service(session)

        group = _make_group()
        subject = _make_subject(group.id)
        entry = _make_entry(group, subject)

        svc.group_repo.get_by_code = AsyncMock(return_value=group)
        svc.entry_repo.get_day_schedule = AsyncMock(return_value=[entry])
        svc.override_repo.get_entry_overrides = AsyncMock(return_value=[])
        svc.student_repo.get_user_students = AsyncMock(return_value=[])

        with patch(
            "src.core.services.schedule.ScheduleEntryWithSubject.model_validate",
            side_effect=lambda x: x,
        ):
            result = await svc.get_day_schedule(group.code, date.today())

        assert result.weekday == date.today().isoweekday()
        assert len(result.entries) == 1

    @pytest.mark.asyncio
    async def test_cancelled_entries_excluded(self) -> None:
        session = MagicMock()
        svc = _make_service(session)

        group = _make_group()
        subject = _make_subject(group.id)
        entry = _make_entry(group, subject)

        cancel_override = MagicMock()
        cancel_override.override_type = OverrideType.CANCEL

        svc.group_repo.get_by_code = AsyncMock(return_value=group)
        svc.entry_repo.get_day_schedule = AsyncMock(return_value=[entry])
        svc.override_repo.get_entry_overrides = AsyncMock(return_value=[cancel_override])
        svc.student_repo.get_user_students = AsyncMock(return_value=[])

        result = await svc.get_day_schedule(group.code, date.today())

        assert result.entries == []

    @pytest.mark.asyncio
    async def test_group_not_found_raises(self) -> None:
        session = MagicMock()
        svc = _make_service(session)

        svc.group_repo.get_by_code = AsyncMock(return_value=None)

        with pytest.raises(NotFoundError):
            await svc.get_day_schedule("UNKNOWN", date.today())

    @pytest.mark.asyncio
    async def test_auto_import_on_empty(self) -> None:
        """If no DB entries exist, auto-import from rasp.dmami.ru is attempted."""
        session = MagicMock()
        session.commit = AsyncMock()
        svc = _make_service(session)

        group = _make_group()

        svc.group_repo.get_by_code = AsyncMock(return_value=group)
        # First call returns empty, second call (after import) also empty
        svc.entry_repo.get_day_schedule = AsyncMock(return_value=[])
        svc.entry_repo.has_entries = AsyncMock(return_value=False)
        svc.override_repo.get_entry_overrides = AsyncMock(return_value=[])
        svc.student_repo.get_user_students = AsyncMock(return_value=[])

        with (
            patch(
                "src.core.services.schedule.fetch_group_schedule",
                new_callable=AsyncMock,
                return_value=[],
            ),
            patch.object(svc, "import_schedule", new_callable=AsyncMock) as mock_import,
        ):
            result = await svc.get_day_schedule(group.code, date.today())

        # import_schedule should NOT be called when fetch returns empty list
        mock_import.assert_not_awaited()
        assert result.entries == []

    @pytest.mark.asyncio
    async def test_no_auto_import_for_free_day(self) -> None:
        """День без пар у группы с расписанием не запускает импорт (#139)."""
        session = MagicMock()
        svc = _make_service(session)
        group = _make_group()
        svc.group_repo.get_by_code = AsyncMock(return_value=group)
        svc.entry_repo.get_day_schedule = AsyncMock(return_value=[])
        svc.entry_repo.has_entries = AsyncMock(return_value=True)
        svc.override_repo.get_add_overrides_for_date = AsyncMock(return_value=[])

        with patch(
            "src.core.services.schedule.fetch_group_schedule", new_callable=AsyncMock
        ) as fetch:
            result = await svc.get_day_schedule(group.code, date.today())

        fetch.assert_not_awaited()
        assert result.entries == []


# ---------------------------------------------------------------------------
# get_week_schedule
# ---------------------------------------------------------------------------


class TestGetWeekSchedule:
    @staticmethod
    def _service(entries: list[ScheduleEntry], group: Group) -> ScheduleService:
        svc = _make_service(MagicMock())
        svc.group_repo.get_by_code = AsyncMock(return_value=group)
        svc.entry_repo.get_group_schedule = AsyncMock(return_value=entries)
        svc.override_repo.get_overrides_for_entries = AsyncMock(return_value=[])
        svc.override_repo.get_add_overrides_between = AsyncMock(return_value=[])
        svc.student_repo.get_user_students = AsyncMock(return_value=[])
        return svc

    @pytest.mark.asyncio
    async def test_returns_six_days(self) -> None:
        group = _make_group()
        svc = self._service([], group)

        with patch(
            "src.core.services.schedule.fetch_group_schedule",
            new_callable=AsyncMock,
            return_value=[],
        ):
            result = await svc.get_week_schedule(group.code)

        assert len(result) == 6

    @pytest.mark.asyncio
    async def test_queries_do_not_depend_on_number_of_lessons(self) -> None:
        """Неделя берёт переопределения одним запросом, а не по запросу на занятие."""
        group = _make_group()
        subject = _make_subject(group.id)
        entries = [_make_entry(group, subject, weekday=d) for d in (1, 2, 3, 4, 5)]
        svc = self._service(entries, group)

        await svc.get_week_schedule(group.code, date(2026, 10, 12))

        svc.entry_repo.get_group_schedule.assert_awaited_once()
        svc.override_repo.get_overrides_for_entries.assert_awaited_once()
        svc.override_repo.get_add_overrides_between.assert_awaited_once()
        svc.override_repo.get_entry_overrides.assert_not_called()
        svc.entry_repo.get_day_schedule.assert_not_called()

    @pytest.mark.asyncio
    async def test_no_import_when_group_has_schedule(self) -> None:
        group = _make_group()
        entry = _make_entry(group, _make_subject(group.id))
        svc = self._service([entry], group)

        with patch(
            "src.core.services.schedule.fetch_group_schedule",
            new_callable=AsyncMock,
        ) as mock_fetch:
            await svc.get_week_schedule(group.code, date(2026, 10, 12))

        mock_fetch.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_imports_once_when_group_is_empty(self) -> None:
        """Пустая суббота не должна дёргать rasp.dmami.ru: импорт один на всю неделю."""
        group = _make_group()
        svc = self._service([], group)

        with (
            patch(
                "src.core.services.schedule.fetch_group_schedule",
                new_callable=AsyncMock,
                return_value=[{"weekday": 1}],
            ) as mock_fetch,
            patch.object(svc, "import_schedule", new_callable=AsyncMock) as mock_import,
        ):
            await svc.get_week_schedule(group.code, date(2026, 10, 12))

        mock_fetch.assert_awaited_once_with(group.code)
        mock_import.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_import_failure_does_not_break_week(self) -> None:
        group = _make_group()
        svc = self._service([], group)

        with patch(
            "src.core.services.schedule.fetch_group_schedule",
            new_callable=AsyncMock,
            side_effect=RuntimeError("rasp is down"),
        ):
            result = await svc.get_week_schedule(group.code, date(2026, 10, 12))

        assert len(result) == 6
        assert all(day.entries == [] for day in result)

    @pytest.mark.asyncio
    async def test_unknown_group_raises(self) -> None:
        svc = _make_service(MagicMock())
        svc.group_repo.get_by_code = AsyncMock(return_value=None)

        with pytest.raises(NotFoundError):
            await svc.get_week_schedule("UNKNOWN")


# ---------------------------------------------------------------------------
# create_override
# ---------------------------------------------------------------------------


class TestCreateOverride:
    @pytest.mark.asyncio
    async def test_personal_override_created(self) -> None:
        session = MagicMock()
        session.commit = AsyncMock()
        svc = _make_service(session)

        group = _make_group()
        subject = _make_subject(group.id)
        entry = _make_entry(group, subject)
        user_id = _uuid()
        student = _make_student(user_id, group.id)

        override = MagicMock()
        svc.entry_repo.get = AsyncMock(return_value=entry)
        svc.override_repo.create = AsyncMock(return_value=override)
        svc.student_repo.get_user_students = AsyncMock(return_value=[student])

        result = await svc.create_override(
            entry.id,
            scope=OverrideScope.PERSONAL,
            override_type=OverrideType.CANCEL,
            author_id=user_id,
        )

        assert result is override
        svc.override_repo.create.assert_awaited_once()
        # личное переопределение привязано к студенту (а не к пользователю)
        assert svc.override_repo.create.await_args.kwargs["student_id"] == student.id

    @pytest.mark.asyncio
    async def test_personal_override_uses_student_of_entry_group(self) -> None:
        """Пользователь в двух группах: берётся студент той группы, к которой относится занятие."""
        session = MagicMock()
        session.commit = AsyncMock()
        svc = _make_service(session)

        group = _make_group()
        entry = _make_entry(group, _make_subject(group.id))
        user_id = _uuid()
        other_group_student = _make_student(user_id, _uuid())
        entry_group_student = _make_student(user_id, group.id)

        svc.entry_repo.get = AsyncMock(return_value=entry)
        svc.override_repo.create = AsyncMock(return_value=MagicMock())
        svc.student_repo.get_user_students = AsyncMock(
            return_value=[other_group_student, entry_group_student]
        )

        await svc.create_override(
            entry.id,
            scope=OverrideScope.PERSONAL,
            override_type=OverrideType.SKIP,
            author_id=user_id,
        )

        assert svc.override_repo.create.await_args.kwargs["student_id"] == entry_group_student.id

    @pytest.mark.asyncio
    async def test_personal_override_requires_group_membership(self) -> None:
        session = MagicMock()
        session.commit = AsyncMock()
        svc = _make_service(session)

        group = _make_group()
        entry = _make_entry(group, _make_subject(group.id))

        svc.entry_repo.get = AsyncMock(return_value=entry)
        svc.override_repo.create = AsyncMock()
        svc.student_repo.get_user_students = AsyncMock(return_value=[])

        with pytest.raises(AuthorizationError):
            await svc.create_override(
                entry.id,
                scope=OverrideScope.PERSONAL,
                override_type=OverrideType.SKIP,
                author_id=_uuid(),
            )

        svc.override_repo.create.assert_not_awaited()
        session.commit.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_group_add_override_has_no_student(self) -> None:
        """Группой делятся любым ADD-событием: студент не хранится, и не падаем без членства."""
        session = MagicMock()
        session.commit = AsyncMock()
        svc = _make_service(session)

        group = _make_group()
        entry = _make_entry(group, _make_subject(group.id))

        override = MagicMock()
        svc.entry_repo.get = AsyncMock(return_value=entry)
        svc.override_repo.create = AsyncMock(return_value=override)
        svc.student_repo.get_user_students = AsyncMock(return_value=[])

        result = await svc.create_override(
            entry.id,
            scope=OverrideScope.GROUP,
            override_type=OverrideType.ADD,
            author_id=_uuid(),
        )

        assert result is override
        assert svc.override_repo.create.await_args.kwargs["student_id"] is None

    @pytest.mark.asyncio
    async def test_group_cancel_by_starosta_has_no_student(self) -> None:
        session = MagicMock()
        session.commit = AsyncMock()
        svc = _make_service(session)

        group = _make_group()
        entry = _make_entry(group, _make_subject(group.id))
        user_id = _uuid()
        starosta = _make_student(user_id, group.id, role=StudentRole.STAROSTA)

        svc.entry_repo.get = AsyncMock(return_value=entry)
        svc.override_repo.create = AsyncMock(return_value=MagicMock())
        svc.student_repo.get_user_students = AsyncMock(return_value=[starosta])

        await svc.create_override(
            entry.id,
            scope=OverrideScope.GROUP,
            override_type=OverrideType.CANCEL,
            author_id=user_id,
        )

        assert svc.override_repo.create.await_args.kwargs["student_id"] is None

    @pytest.mark.asyncio
    async def test_group_override_requires_starosta(self) -> None:
        session = MagicMock()
        svc = _make_service(session)

        group = _make_group()
        subject = _make_subject(group.id)
        entry = _make_entry(group, subject)
        user_id = _uuid()

        plain_student = _make_student(user_id, group.id, role=StudentRole.STUDENT)

        svc.entry_repo.get = AsyncMock(return_value=entry)
        svc.student_repo.get_user_students = AsyncMock(return_value=[plain_student])

        with pytest.raises(AuthorizationError, match="starosta"):
            await svc.create_override(
                entry.id,
                scope=OverrideScope.GROUP,
                override_type=OverrideType.CANCEL,
                author_id=user_id,
            )

    @pytest.mark.asyncio
    async def test_entry_not_found_raises(self) -> None:
        session = MagicMock()
        svc = _make_service(session)

        svc.entry_repo.get = AsyncMock(return_value=None)

        with pytest.raises(NotFoundError):
            await svc.create_override(
                _uuid(),
                scope=OverrideScope.PERSONAL,
                override_type=OverrideType.CANCEL,
                author_id=_uuid(),
            )
