"""rasp.dmami.ru/site/group?session=1"""

import json
from pathlib import Path
from typing import Any

import pytest

from src.core.session import normalize_session_item
from src.integrations.rasp_parser import RaspParser

FIXTURE = Path(__file__).parent.parent / "fixtures" / "rasp_session_241_327.json"


@pytest.fixture
def response() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(FIXTURE.read_text(encoding="utf-8"))
    return data


@pytest.fixture
def parser() -> RaspParser:
    return RaspParser()


class TestParseSessionResponse:
    def test_parses_all_lessons(self, parser: RaspParser, response: dict[str, Any]) -> None:
        items = parser._parse_session_response(response, "241-327")

        assert items is not None
        assert len(items) == 12

    def test_item_fields(self, parser: RaspParser, response: dict[str, Any]) -> None:
        items = parser._parse_session_response(response)

        assert items is not None
        economics = next(i for i in items if i["subject"] == "Экономика" and i["pair_number"] == 2)
        assert economics == {
            "subject": "Экономика",
            "date": "2027-01-12",
            "pair_number": 2,
            "start_time": "10:40",
            "end_time": "12:10",
            "lesson_type": "Зачет",
            "teacher": "Сергиенко Екатерина Геннадьевна",
            "location": "Webinar",
            "room": None,
            "external_link": None,
        }

    def test_lesson_without_teacher(self, parser: RaspParser, response: dict[str, Any]) -> None:
        items = parser._parse_session_response(response)

        assert items is not None
        first = items[0]
        assert first["subject"] == "Проектная деятельность"
        assert first["teacher"] is None

    def test_sorted_by_date_and_pair(self, parser: RaspParser, response: dict[str, Any]) -> None:
        items = parser._parse_session_response(response)

        assert items is not None
        keys = [(i["date"], i["pair_number"]) for i in items]
        assert keys == sorted(keys)

    def test_empty_days_are_skipped(self, parser: RaspParser, response: dict[str, Any]) -> None:
        items = parser._parse_session_response(response)

        assert items is not None
        assert "2027-01-17" not in {i["date"] for i in items}

    def test_every_item_is_accepted_by_import(
        self, parser: RaspParser, response: dict[str, Any]
    ) -> None:
        items = parser._parse_session_response(response)

        assert items is not None
        normalized = [normalize_session_item(i) for i in items]
        assert all(n is not None for n in normalized)
        types = {n["lesson_type"] for n in normalized if n}
        assert types == {"Зачет", "Диф. зачет", "Экзамен", "Консультация"}

    def test_times_follow_pair_grid(self, parser: RaspParser, response: dict[str, Any]) -> None:
        items = parser._parse_session_response(response)

        assert items is not None
        starts = {i["pair_number"]: i["start_time"] for i in items}
        assert starts[1] == "09:00"
        assert starts[4] == "14:30"
        assert starts[6] == "17:50"

    def test_same_lesson_twice_in_one_pair_is_collapsed(
        self, parser: RaspParser, response: dict[str, Any]
    ) -> None:
        day = response["grid"]["2027-01-11"]
        day["2"].append(dict(day["2"][0]))

        items = parser._parse_session_response(response)

        assert items is not None
        assert sum(1 for i in items if i["date"] == "2027-01-11") == 1


class TestSessionNotFound:
    """Всё, из чего нельзя собрать расписание, даёт None, а не пустой список."""

    @pytest.mark.parametrize(
        "data",
        [
            {},
            {"status": "error", "message": "Не указана группа"},
            {"status": "ok", "grid": {}, "isSession": True},
            {"status": "ok", "grid": {"2027-01-11": {"1": [], "2": []}}, "isSession": True},
            {"status": "ok", "grid": {"1": {"1": [{"sbj": "X"}]}}, "isSession": False},
            {"status": "ok", "grid": {"1": {"1": [{"sbj": "X"}]}}},
            {"status": "ok", "grid": [], "isSession": True},
        ],
    )
    def test_returns_none(self, parser: RaspParser, data: dict[str, Any]) -> None:
        assert parser._parse_session_response(data, "241-327") is None

    def test_garbage_entries_are_ignored(self, parser: RaspParser) -> None:
        data = {
            "isSession": True,
            "grid": {
                "not-a-date": {"1": [{"sbj": "A"}]},
                "2027-01-11": {"x": [{"sbj": "B"}], "1": "oops", "2": [None, {"sbj": ""}]},
            },
        }

        assert parser._parse_session_response(data) is None
