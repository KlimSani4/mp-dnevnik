"""«Предметы» (#165): семестры, работы, материалы, личный учёт — API на PostgreSQL."""

from collections.abc import AsyncIterator
from datetime import date, time, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.api.app import create_app
from src.api.deps import get_db_session
from src.core.academic import term_for
from src.core.models.base import Base
from src.core.models.group import Group, Student, StudentRole
from src.core.models.schedule import ScheduleEntry, Subject
from src.core.models.user import User
from src.core.services import subject as subject_service
from src.shared.security import create_access_token
from tests.conftest import TEST_DATABASE_URL

CODE = "241-327"
CURRENT = term_for(CODE, subject_service.moscow_today())
assert CURRENT is not None
NOW = CURRENT.semester

Ctx = tuple[AsyncClient, dict[str, Any], async_sessionmaker[AsyncSession]]


@pytest.fixture
async def ctx() -> AsyncIterator[Ctx]:
    eng: AsyncEngine = create_async_engine(TEST_DATABASE_URL)
    try:
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except (OSError, SQLAlchemyError) as e:
        await eng.dispose()
        pytest.skip(f"PostgreSQL недоступна: {e}")
    maker = async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    async with maker() as s:
        users = {
            n: User(display_name=n, is_moderator=n == "mod")
            for n in ("head", "anna", "boris", "pending", "outsider", "mod")
        }
        s.add_all(users.values())
        await s.flush()
        group = Group(code=CODE, name=CODE, owner_id=users["head"].id, settings={})
        s.add(group)
        await s.flush()
        s.add_all(
            [
                Student(
                    user_id=users["head"].id,
                    group_id=group.id,
                    role=StudentRole.STAROSTA,
                    verified=True,
                ),
                Student(user_id=users["anna"].id, group_id=group.id, verified=True),
                Student(user_id=users["boris"].id, group_id=group.id, verified=True),
                Student(user_id=users["pending"].id, group_id=group.id, verified=False),
            ]
        )
        nets = Subject(name="Сети ЭВМ", group_id=group.id, first_semester=NOW, last_semester=NOW)
        old = Subject(
            name="Матанализ", group_id=group.id, first_semester=NOW - 2, last_semester=NOW - 1
        )
        mine = Subject(
            name="Английский с репетитором",
            group_id=group.id,
            is_custom=True,
            owner_id=users["anna"].id,
        )
        s.add_all([nets, old, mine])
        await s.flush()
        s.add(
            ScheduleEntry(
                group_id=group.id,
                subject_id=nets.id,
                weekday=3,
                pair_number=2,
                start_time=time(10, 40),
                end_time=time(12, 10),
                lesson_type="Лекция",
                teacher="Иванов И. И.",
                external_link="https://webinar.example/nets",
            )
        )
        group.settings = {"subject_requirements": {str(nets.id): {"total": 3}}}
        await s.commit()
        ids = {n: u.id for n, u in users.items()} | {
            "nets": nets.id,
            "old": old.id,
            "mine": mine.id,
        }

    async def override() -> AsyncIterator[AsyncSession]:
        async with maker() as session:
            yield session

    app = create_app()
    app.dependency_overrides[get_db_session] = override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t/api/v1") as c:
        yield c, ids, maker
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await eng.dispose()


def _auth(uid: Any) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_access_token({'sub': str(uid)})}"}


async def test_list_filters_by_semester(ctx: Ctx) -> None:
    c, ids, _ = ctx
    r = await c.get(f"/subjects?group={CODE}", headers=_auth(ids["anna"]))
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["current_semester"] == NOW and data["selected_semester"] == NOW
    names = [s["name"] for s in data["subjects"]]
    assert "Сети ЭВМ" in names and "Матанализ" not in names
    assert "Английский с репетитором" in names  # личный — без семестра, виден всегда
    sems = {o["number"]: o for o in data["semesters"]}
    assert set(sems) == {NOW - 2, NOW - 1, NOW} and sems[NOW]["is_current"]
    assert sems[NOW]["course"] == CURRENT.course

    r = await c.get(f"/subjects?group={CODE}&semester={NOW - 1}", headers=_auth(ids["anna"]))
    assert [s["name"] for s in r.json()["subjects"]] == ["Английский с репетитором", "Матанализ"]
    r = await c.get(f"/subjects?group={CODE}&all=true", headers=_auth(ids["anna"]))
    assert r.json()["selected_semester"] is None and len(r.json()["subjects"]) == 3

    # Личный предмет другого не виден
    r = await c.get(f"/subjects?group={CODE}", headers=_auth(ids["boris"]))
    assert "Английский с репетитором" not in [s["name"] for s in r.json()["subjects"]]


async def test_access(ctx: Ctx) -> None:
    c, ids, _ = ctx
    r = await c.get(f"/subjects?group={CODE}", headers=_auth(ids["outsider"]))
    assert r.status_code == 403 and r.json()["code"] == "NOT_MEMBER"
    assert (
        await c.get(f"/subjects/{ids['nets']}", headers=_auth(ids["outsider"]))
    ).status_code == 403

    # Заявка ещё не подтверждена: смотреть можно, добавлять — нет
    r = await c.get(f"/subjects?group={CODE}", headers=_auth(ids["pending"]))
    assert r.status_code == 200 and r.json()["can_write"] is False
    r = await c.get(f"/subjects/{ids['nets']}", headers=_auth(ids["pending"]))
    assert r.status_code == 200 and r.json()["can_write"] is False
    for path, body in (
        ("materials", {"kind": "theory", "title": "x", "url": "https://a.b/c"}),
        ("tags", {"tags": ["x"]}),
    ):
        r = await c.post(
            f"/subjects/{ids['nets']}/{path}", json=body, headers=_auth(ids["pending"])
        )
        assert r.status_code == 403 and r.json()["code"] == "NOT_VERIFIED", path
    assert (await c.get(f"/subjects?group={CODE}", headers=_auth(ids["mod"]))).status_code == 200
    r = await c.get(f"/subjects/{ids['mine']}", headers=_auth(ids["boris"]))
    assert r.status_code == 404


async def _gid(maker: Any) -> Any:
    async with maker() as s:
        return (await s.execute(select(Group.id).where(Group.code == CODE))).scalar_one()


async def test_works_are_assignments(ctx: Ctx) -> None:
    """Работы — это задания с типом: сводка, допуск, дедлайны считаются по ним."""
    c, ids, maker = ctx
    nets = ids["nets"]
    gid = str(await _gid(maker))
    deadline = (subject_service.moscow_today() + timedelta(days=5)).isoformat() + "T20:59:00Z"

    async def create(uid: Any, **body: Any) -> dict[str, Any]:
        r = await c.post(
            "/assignments",
            json={"group_id": gid, "subject_id": str(nets)} | body,
            headers=_auth(uid),
        )
        assert r.status_code == 201, r.text
        return r.json()

    lab1 = await create(
        ids["head"], title="Сокеты", kind="lab", number=1, max_points=10, deadline=deadline
    )
    assert lab1["kind"] == "lab" and lab1["number"] == 1 and lab1["semester"] == NOW
    await create(ids["anna"], title="HTTP", kind="lab", number=2, max_points=15)  # без дедлайна
    await create(ids["head"], title="Доклад", max_points=5)  # обычное задание
    await create(ids["anna"], title="Конспект", is_personal=True)  # личное — только Анне

    r = await c.patch(
        f"/tasks/{lab1['id']}", json={"state": "done", "points": 8.5}, headers=_auth(ids["anna"])
    )
    assert r.status_code == 200, r.text

    d = (await c.get(f"/subjects/{nets}", headers=_auth(ids["anna"]))).json()
    assert "works" not in d
    assert (d["works_total"], d["works_passed"]) == (4, 1)
    assert (d["labs_total"], d["labs_passed"]) == (2, 1)
    assert d["points"] == 8.5 and d["max_points"] == 30
    assert d["required"] == 3 and d["required_left"] == 2
    assert d["next_deadline"] is None  # единственный дедлайн уже сдан
    assert d["teachers"] == ["Иванов И. И."]
    assert d["lectures"][0]["url"] == "https://webinar.example/nets"
    assert d["schedule"][0]["room"] is None and d["schedule"][0]["weekday"] == 3

    b = (await c.get(f"/subjects/{nets}", headers=_auth(ids["boris"]))).json()
    assert (b["works_total"], b["works_passed"], b["points"]) == (3, 0, 0)
    assert b["next_deadline"]["title"] == "Сокеты"

    # Прошлый семестр: задание с дедлайном тогда — не в текущей сводке
    r = await c.patch(
        f"/assignments/{lab1['id']}",
        json={"deadline": "2025-03-01T10:00:00Z", "max_points": None},
        headers=_auth(ids["head"]),
    )
    assert r.json()["semester"] == 2 and r.json()["max_points"] is None
    b = (await c.get(f"/subjects/{nets}?semester={NOW}", headers=_auth(ids["boris"]))).json()
    assert b["works_total"] == 2


async def test_materials(ctx: Ctx) -> None:
    c, ids, _ = ctx
    nets = ids["nets"]
    r = await c.post(
        f"/subjects/{nets}/materials",
        json={
            "kind": "presentation",
            "title": "Лекция 1. Модель OSI",
            "url": "https://disk.example/osi.pdf",
        },
        headers=_auth(ids["head"]),
    )
    assert r.status_code == 201
    r = await c.post(
        f"/subjects/{nets}/materials",
        json={
            "kind": "recording",
            "title": "Запись 1",
            "url": "https://video.example/1",
            "lecture_date": "2026-11-25",
        },
        headers=_auth(ids["head"]),
    )
    d = r.json()
    assert [m["title"] for m in d["materials_list"]] == ["Лекция 1. Модель OSI"]
    assert [lec["source"] for lec in d["lectures"]] == ["schedule", "material"]
    assert d["materials"] == 2

    # Опасные ссылки не принимаем
    r = await c.post(
        f"/subjects/{nets}/materials",
        json={"kind": "theory", "title": "x", "url": "javascript:alert(1)"},
        headers=_auth(ids["head"]),
    )
    assert r.status_code == 422


async def test_queue_passed_marks_lab(ctx: Ctx) -> None:
    c, ids, maker = ctx
    nets = ids["nets"]
    gid = str(await _gid(maker))
    r = await c.post(
        "/assignments",
        json={"group_id": gid, "subject_id": str(nets), "title": "ЛР3", "kind": "lab", "number": 3},
        headers=_auth(ids["head"]),
    )
    assert r.status_code == 201
    async with maker() as s:
        n = await subject_service.mark_labs_passed(s, nets, ids["boris"], [3, 4])
        await s.commit()
    assert n == 1
    b = (await c.get(f"/subjects/{nets}", headers=_auth(ids["boris"]))).json()
    assert b["labs_passed"] == 1 and b["works_passed"] == 1
    # Повторно — без дублей
    async with maker() as s:
        assert await subject_service.mark_labs_passed(s, nets, ids["boris"], [3]) == 1
        await s.commit()
    tasks = (await c.get(f"/tasks?group_id={gid}", headers=_auth(ids["boris"]))).json()
    assert [t["state"] for t in tasks if t["assignment"]["title"] == "ЛР3"] == ["done"]


async def test_import_marks_semesters(ctx: Ctx) -> None:
    from src.core.services.schedule import mark_semester

    s = Subject(name="x")
    mark_semester(s, term_for(CODE, date(2024, 10, 1)))
    mark_semester(s, term_for(CODE, date(2026, 3, 1)))
    assert (s.first_semester, s.last_semester) == (1, 4)
    mark_semester(s, None)
    assert (s.first_semester, s.last_semester) == (1, 4)
    assert ctx


async def test_import_semesters_by_dates_and_subgroups(ctx: Ctx) -> None:
    """Семестр — по периоду пар, а не по дню импорта; подгруппы — в базовый (#170)."""
    from src.core.services.schedule import ScheduleService

    c, ids, maker = ctx
    today = subject_service.moscow_today()
    cur = CURRENT
    # Период текущего семестра: сентябрь–январь или февраль–август
    if cur.autumn:
        y = today.year if today.month >= 9 else today.year - 1
        start, end = date(y, 9, 1), date(y + 1, 1, 15)
    else:
        start, end = date(today.year, 2, 9), date(today.year, 6, 30)
    item = {
        "weekday": 2,
        "pair_number": 3,
        "start_time": "12:20",
        "end_time": "13:50",
        "teacher": "Васильев Д. Б.",
        "lesson_type": "Лабораторная работа",
        "date_from": start.isoformat(),
        "date_to": (end + timedelta(days=10)).isoformat(),  # хвост в следующий семестр
    }
    async with maker() as s:
        n = await ScheduleService(s).import_schedule(
            CODE,
            [
                item | {"subject": "Разработка мобильных приложений 1 п/г"},
                item | {"subject": "Разработка мобильных приложений 2 п/г", "pair_number": 4},
            ],
        )
    assert n == 2
    async with maker() as s:
        rows = {
            x.name: x
            for x in (
                await s.execute(select(Subject).where(Subject.name.like("Разработка%")))
            ).scalars()
        }
    base = rows["Разработка мобильных приложений"]
    assert rows["Разработка мобильных приложений 1 п/г"].parent_id == base.id
    assert rows["Разработка мобильных приложений 2 п/г"].parent_id == base.id
    assert (base.first_semester, base.last_semester) == (NOW, NOW)

    data = (await c.get(f"/subjects?group={CODE}", headers=_auth(ids["anna"]))).json()
    names = [x["name"] for x in data["subjects"]]
    assert "Разработка мобильных приложений" in names
    assert not any("п/г" in x for x in names)
    d = (await c.get(f"/subjects/{base.id}", headers=_auth(ids["anna"]))).json()
    assert [x["subgroup"] for x in d["schedule"]] == [1, 2]
    assert d["teachers"] == ["Васильев Д. Б."]
    # Страница варианта открывает базовый
    child = rows["Разработка мобильных приложений 1 п/г"]
    assert (await c.get(f"/subjects/{child.id}", headers=_auth(ids["anna"]))).json()["id"] == str(
        base.id
    )

    # Задание на вариант уходит к базовому; «Сдал» в очереди варианта отмечает лабу
    gid = str(await _gid(maker))
    r = await c.post(
        "/assignments",
        json={
            "group_id": gid,
            "subject_id": str(child.id),
            "title": "ЛР1",
            "kind": "lab",
            "number": 1,
        },
        headers=_auth(ids["head"]),
    )
    assert r.json()["subject_id"] == str(base.id)
    async with maker() as s:
        assert await subject_service.mark_labs_passed(s, child.id, ids["boris"], [1]) == 1
        await s.commit()

    # Повторный импорт: семестр базового не сбивается, варианты не плодятся
    async with maker() as s:
        await ScheduleService(s).import_schedule(
            CODE, [item | {"subject": "Разработка мобильных приложений 1 п/г"}]
        )
    async with maker() as s:
        n_subjects = len(
            (await s.execute(select(Subject).where(Subject.name.like("Разработка%")))).all()
        )
    assert n_subjects == 3


async def test_group_subject_without_dates_only_in_all(ctx: Ctx) -> None:
    c, ids, maker = ctx
    async with maker() as s:
        gid = await _gid(maker)
        s.add(Subject(name="Старый без дат", group_id=gid))
        await s.commit()
    cur = (await c.get(f"/subjects?group={CODE}", headers=_auth(ids["anna"]))).json()
    assert "Старый без дат" not in [x["name"] for x in cur["subjects"]]
    everything = (
        await c.get(f"/subjects?group={CODE}&all=true", headers=_auth(ids["anna"]))
    ).json()
    assert "Старый без дат" in [x["name"] for x in everything["subjects"]]


async def test_tags(ctx: Ctx) -> None:
    c, ids, _ = ctx
    nets = ids["nets"]
    # Участник ставит теги; регистр и # не важны, дубли пропускаются
    r = await c.post(
        f"/subjects/{nets}/tags",
        json={"tags": ["#ИБ ", "сети", "иб", "  "]},
        headers=_auth(ids["anna"]),
    )
    assert r.status_code == 200, r.text
    assert [(t["tag"], t["can_remove"]) for t in r.json()["tags"]] == [("ИБ", True), ("сети", True)]

    # Другой участник видит, но убрать чужой не может; ведущий — может
    r = await c.get(f"/subjects/{nets}", headers=_auth(ids["boris"]))
    assert [t["can_remove"] for t in r.json()["tags"]] == [False, False]
    r = await c.delete(f"/subjects/{nets}/tags/иб", headers=_auth(ids["boris"]))
    assert r.status_code == 403
    r = await c.delete(f"/subjects/{nets}/tags/ИБ", headers=_auth(ids["head"]))
    assert [t["tag"] for t in r.json()["tags"]] == ["сети"]

    # В списке — теги группы со счётчиком и подсказки без уже занятых
    await c.post(
        f"/subjects/{ids['old']}/tags",
        json={"tags": ["Сети", "основа основ"]},
        headers=_auth(ids["anna"]),
    )
    data = (await c.get(f"/subjects?group={CODE}", headers=_auth(ids["anna"]))).json()
    assert [(t["key"], t["count"]) for t in data["group_tags"]] == [
        ("сети", 2),
        ("основа основ", 1),
    ]
    assert "сети" not in data["tag_suggestions"] and "прога" in data["tag_suggestions"]

    # Чужая группа — нельзя
    r = await c.post(f"/subjects/{nets}/tags", json={"tags": ["x"]}, headers=_auth(ids["outsider"]))
    assert r.status_code == 403


async def test_assignment_points(ctx: Ctx) -> None:
    """Максимальный балл задания и полученный балл идут в баллы предмета (#165)."""
    c, ids, maker = ctx
    async with maker() as s:
        gid = (await s.execute(select(Group.id).where(Group.code == CODE))).scalar_one()
    base = {"group_id": str(gid), "subject_id": str(ids["nets"]), "description": "**жирный**"}
    # Дедлайн в прошлом разрешён
    r = await c.post(
        "/assignments",
        json=base | {"title": "ДЗ 1", "deadline": "2020-01-01T10:00:00Z", "max_points": 10},
        headers=_auth(ids["head"]),
    )
    assert r.status_code == 201, r.text
    hw = r.json()["id"]
    assert r.json()["max_points"] == 10
    r = await c.post(
        "/assignments", json=base | {"title": "Без баллов"}, headers=_auth(ids["head"])
    )
    assert r.status_code == 201 and r.json()["max_points"] is None

    async def nets(uid: Any) -> dict[str, Any]:
        r = await c.get(f"/subjects?group={CODE}", headers=_auth(uid))
        return next(x for x in r.json()["subjects"] if x["name"] == "Сети ЭВМ")

    assert (await nets(ids["anna"]))["max_points"] == 10
    assert (await nets(ids["anna"]))["points"] == 0

    r = await c.patch(
        f"/tasks/{hw}", json={"state": "done", "points": 8.5}, headers=_auth(ids["anna"])
    )
    assert r.status_code == 200, r.text
    assert r.json()["points"] == 8.5
    assert (await nets(ids["anna"]))["points"] == 8.5
    assert (await nets(ids["boris"]))["points"] == 0  # балл личный

    # Смена статуса без points балл не трогает, points=null — стирает
    r = await c.patch(f"/tasks/{hw}", json={"state": "review"}, headers=_auth(ids["anna"]))
    assert r.json()["points"] == 8.5
    tasks = (await c.get(f"/tasks?group_id={gid}", headers=_auth(ids["anna"]))).json()
    assert next(t for t in tasks if t["assignment"]["id"] == hw)["points"] == 8.5
    r = await c.patch(
        f"/tasks/{hw}", json={"state": "done", "points": None}, headers=_auth(ids["anna"])
    )
    assert r.json()["points"] is None

    r = await c.patch(f"/assignments/{hw}", json={"max_points": 20}, headers=_auth(ids["head"]))
    assert r.status_code == 200 and r.json()["max_points"] == 20
    r = await c.patch(
        f"/tasks/{hw}", json={"state": "done", "points": -1}, headers=_auth(ids["anna"])
    )
    assert r.status_code == 422


async def test_grades_url_lectures_and_schedule_periods(ctx: Ctx) -> None:
    """Таблица оценок, лекции с модерацией и периоды пар в расписании (#165)."""
    c, ids, _ = ctx
    url = "https://docs.google.com/spreadsheets/d/abc"
    r = await c.put(
        f"/subjects/{ids['nets']}/grades-url", json={"url": url}, headers=_auth(ids["anna"])
    )
    assert r.status_code == 403
    r = await c.put(
        f"/subjects/{ids['nets']}/grades-url",
        json={"url": "javascript:alert(1)"},
        headers=_auth(ids["head"]),
    )
    assert r.status_code == 422
    r = await c.put(
        f"/subjects/{ids['nets']}/grades-url", json={"url": url}, headers=_auth(ids["head"])
    )
    assert r.status_code == 200 and r.json()["grades_url"] == url
    lst = (await c.get(f"/subjects?group={CODE}", headers=_auth(ids["anna"]))).json()
    assert next(x for x in lst["subjects"] if x["name"] == "Сети ЭВМ")["grades_url"] == url
    r = await c.put(
        f"/subjects/{ids['nets']}/grades-url", json={"url": ""}, headers=_auth(ids["head"])
    )
    assert r.json()["grades_url"] is None

    # Лекция от участника: в «Лекциях» с материалом (на проверке), не в «Теории»
    r = await c.post(
        f"/subjects/{ids['nets']}/materials",
        json={"kind": "lecture", "title": "Лекция 3", "url": "https://disk.example/l3"},
        headers=_auth(ids["anna"]),
    )
    assert r.status_code == 201, r.text
    d = r.json()
    assert all(m["kind"] not in ("lecture", "recording") for m in d["materials_list"])
    lec = next(x for x in d["lectures"] if x["title"] == "Лекция 3")
    assert lec["material"]["status"] == "pending" and lec["material"]["is_mine"]

    # Периоды у пар в расписании
    assert all("date_from" in slot and "date_to" in slot for slot in d["schedule"])


async def test_work_without_title_gets_kind_and_number(ctx: Ctx) -> None:
    """Лабу можно создать без названия: «Лабораторная работа №6» (#165)."""
    c, ids, maker = ctx
    gid = str(await _gid(maker))
    base = {"group_id": gid, "subject_id": str(ids["nets"])}
    r = await c.post(
        "/assignments", json=base | {"kind": "lab", "number": 6}, headers=_auth(ids["head"])
    )
    assert r.status_code == 201, r.text
    lab = r.json()
    assert lab["title"] == "Лабораторная работа №6"
    r = await c.post(
        "/assignments", json=base | {"kind": "homework", "title": "  "}, headers=_auth(ids["head"])
    )
    assert r.json()["title"] == "Домашняя работа"
    # Обычному заданию название обязательно
    r = await c.post("/assignments", json=base | {"title": ""}, headers=_auth(ids["head"]))
    assert r.status_code == 422

    # Автоназвание следует за номером; своё название — нет
    r = await c.patch(f"/assignments/{lab['id']}", json={"number": 7}, headers=_auth(ids["head"]))
    assert r.json()["title"] == "Лабораторная работа №7"
    r = await c.patch(
        f"/assignments/{lab['id']}", json={"title": "Сокеты"}, headers=_auth(ids["head"])
    )
    r = await c.patch(f"/assignments/{lab['id']}", json={"number": 8}, headers=_auth(ids["head"]))
    assert r.json()["title"] == "Сокеты"
    r = await c.patch(f"/assignments/{lab['id']}", json={"title": ""}, headers=_auth(ids["head"]))
    assert r.json()["title"] == "Лабораторная работа №8"
    r = await c.patch(
        f"/assignments/{lab['id']}", json={"title": "", "kind": None}, headers=_auth(ids["head"])
    )
    assert r.status_code == 422


def test_schema_outdated_detection() -> None:
    """Неприменённая миграция узнаётся по ошибке Postgres (#165)."""
    from src.api.app import is_schema_outdated

    class UndefinedColumnError(Exception):
        pass

    class DBAPIError(Exception):
        def __init__(self, orig: Exception) -> None:
            self.orig = orig

    assert is_schema_outdated(DBAPIError(UndefinedColumnError()))
    assert not is_schema_outdated(DBAPIError(ValueError()))
    assert not is_schema_outdated(RuntimeError("x"))
