"""sync_session_schedule: пустой или сбойный ответ rasp не стирает сохранённую сессию."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from src.core.services.schedule import ScheduleService
from src.shared.exceptions import ExternalServiceError

FETCH = "src.core.services.schedule.fetch_session_schedule"

GOOD_ITEM = {
    "subject": "Экономика",
    "date": "2027-01-12",
    "pair_number": 2,
    "start_time": "10:40",
    "end_time": "12:10",
    "lesson_type": "Зачет",
}


def _service() -> ScheduleService:
    svc = ScheduleService(MagicMock(), None)
    svc.import_session_schedule = AsyncMock(return_value=1)  # type: ignore[method-assign]
    return svc


class TestSyncSessionSchedule:
    @pytest.mark.asyncio
    @pytest.mark.parametrize("fetched", [None, []])
    async def test_nothing_found_does_not_import(
        self, fetched: list[dict[str, str]] | None
    ) -> None:
        svc = _service()

        with patch(FETCH, new_callable=AsyncMock, return_value=fetched):
            result = await svc.sync_session_schedule("241-327")

        assert result is None
        svc.import_session_schedule.assert_not_awaited()  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_unusable_items_do_not_import(self) -> None:
        """Формат сайта поменялся: записи есть, но разобрать их нельзя. Сохранённое не трогаем."""
        svc = _service()
        items = [{"subject": "", "date": "2027-01-12"}, {"subject": "X", "date": "bad"}]

        with patch(FETCH, new_callable=AsyncMock, return_value=items):
            result = await svc.sync_session_schedule("241-327")

        assert result is None
        svc.import_session_schedule.assert_not_awaited()  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_fetch_error_does_not_import(self) -> None:
        svc = _service()

        with (
            patch(FETCH, new_callable=AsyncMock, side_effect=ExternalServiceError("down")),
            pytest.raises(ExternalServiceError),
        ):
            await svc.sync_session_schedule("241-327")

        svc.import_session_schedule.assert_not_awaited()  # type: ignore[attr-defined]

    @pytest.mark.asyncio
    async def test_found_lessons_are_imported(self) -> None:
        svc = _service()

        with patch(FETCH, new_callable=AsyncMock, return_value=[GOOD_ITEM]):
            result = await svc.sync_session_schedule("241-327")

        assert result == 1
        svc.import_session_schedule.assert_awaited_once_with(  # type: ignore[attr-defined]
            "241-327", [GOOD_ITEM]
        )
