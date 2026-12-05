"""Семестры предметов по датам и подгруппы (#170).

1. subjects.parent_id: «Разработка мобильных приложений 1 п/г» и «… 2 п/г»
   привязываются к базовому «Разработка мобильных приложений» (если базового нет —
   он создаётся). Задания, материалы, теги и норма допуска вариантов переносятся
   на базовый: в «Предметах» он один, в расписании варианты остаются как в rasp.
2. first_semester / last_semester пересчитываются по датам, а не по дню миграции:
   в 011 всем предметам групп проставился текущий семестр, и старые предметы
   попали в текущий. Даты — период пар из расписания, дедлайны заданий, очереди.
   Семестры считаются от года поступления (первые две цифры кода группы):
   сентябрь–январь — нечётный, февраль–август — чётный. Нет дат — NULL:
   предмет виден только во «Всех семестрах».

Revision ID: 015
Revises: 014
"""

import json
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import date, timedelta

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import UUID

from alembic import op

revision: str = "015"
down_revision: str | None = "014"
branch_labels: str | Sequence[str] | None = None
depends_on: str | None = None

# Хвост периода в расписании иногда заходит на первые дни следующего семестра
# (сессия, «по 03.02»). Последнюю дату периода сдвигаем, чтобы не цеплять его.
TAIL = timedelta(days=14)


def _columns(table: str) -> set[str]:
    return {c["name"] for c in sa.inspect(op.get_bind()).get_columns(table)}


def upgrade() -> None:
    if "parent_id" not in _columns("subjects"):
        op.add_column(
            "subjects",
            sa.Column(
                "parent_id",
                UUID(as_uuid=True),
                sa.ForeignKey("subjects.id", ondelete="SET NULL"),
            ),
        )
        op.create_index("ix_subjects_parent_id", "subjects", ["parent_id"])
    bind = op.get_bind()
    _link_subgroups(bind)
    _recompute_semesters(bind)


def _link_subgroups(bind: sa.Connection) -> None:
    from src.core.subgroups import split_subgroup

    rows = bind.execute(
        sa.text(
            "SELECT id, name, group_id FROM subjects "
            "WHERE NOT is_custom AND group_id IS NOT NULL AND parent_id IS NULL"
        )
    ).all()
    by_name = {(g, n): i for i, n, g in rows}
    links: dict[uuid.UUID, uuid.UUID] = {}
    for sid, name, group_id in rows:
        base, sub = split_subgroup(name)
        if sub is None:
            continue
        parent = by_name.get((group_id, base))
        if parent is None:
            parent = uuid.uuid4()
            bind.execute(
                sa.text(
                    "INSERT INTO subjects (id, name, group_id, is_custom) "
                    "VALUES (:id, :name, :g, false)"
                ),
                {"id": parent, "name": base, "g": group_id},
            )
            by_name[(group_id, base)] = parent
        links[sid] = parent

    for child, parent in links.items():
        params = {"c": child, "p": parent}
        bind.execute(sa.text("UPDATE subjects SET parent_id = :p WHERE id = :c"), params)
        bind.execute(
            sa.text("UPDATE assignments SET subject_id = :p WHERE subject_id = :c"), params
        )
        bind.execute(
            sa.text("UPDATE subject_materials SET subject_id = :p WHERE subject_id = :c"), params
        )
        bind.execute(
            sa.text(
                "INSERT INTO subject_tags (id, subject_id, tag, key, author_id, created_at, "
                "updated_at) SELECT gen_random_uuid(), :p, tag, key, author_id, created_at, "
                "updated_at FROM subject_tags t WHERE t.subject_id = :c AND NOT EXISTS ("
                "SELECT 1 FROM subject_tags x WHERE x.subject_id = :p AND x.key = t.key)"
            ),
            params,
        )
        bind.execute(sa.text("DELETE FROM subject_tags WHERE subject_id = :c"), params)

    # Норма допуска хранится в настройках группы по id предмета
    for group_id, settings in bind.execute(
        sa.text("SELECT id, settings FROM groups WHERE settings ? 'subject_requirements'")
    ).all():
        reqs = dict((settings or {}).get("subject_requirements") or {})
        changed = False
        for child, parent in links.items():
            value = reqs.pop(str(child), None)
            if value is not None:
                changed = True
                reqs.setdefault(str(parent), value)
        if changed:
            bind.execute(
                sa.text("UPDATE groups SET settings = CAST(:s AS jsonb) WHERE id = :g"),
                {"s": json.dumps({**settings, "subject_requirements": reqs}), "g": group_id},
            )


def _recompute_semesters(bind: sa.Connection) -> None:
    from src.core.academic import semesters_span

    subjects = bind.execute(
        sa.text(
            "SELECT s.id, s.parent_id, g.code FROM subjects s JOIN groups g ON g.id = s.group_id "
            "WHERE NOT s.is_custom"
        )
    ).all()
    family = {sid: parent or sid for sid, parent, _ in subjects}
    code = {sid: c for sid, _, c in subjects}
    days: dict[uuid.UUID, list[date]] = defaultdict(list)
    today = date.today()

    def add(subject_id: uuid.UUID, *ds: date | None) -> None:
        if subject_id not in family:
            return
        for d in ds:
            if d is not None:
                days[subject_id].append(d)
                days[family[subject_id]].append(d)

    for sid, d_from, d_to in bind.execute(
        sa.text("SELECT subject_id, date_from, date_to FROM schedule_entries")
    ).all():
        if d_from is None and d_to is None:
            add(sid, today)  # пара в текущем расписании без периода — идёт сейчас
            continue
        start = d_from or d_to
        end = max(start, (d_to or d_from) - TAIL)
        add(sid, start, end)
    for sid, d in bind.execute(
        sa.text(
            "SELECT subject_id, COALESCE((deadline AT TIME ZONE 'Europe/Moscow')::date, "
            "created_at::date) FROM assignments"
        )
    ).all():
        add(sid, d)
    for sid, d in bind.execute(
        sa.text("SELECT subject_id, lesson_date FROM lab_queues WHERE subject_id IS NOT NULL")
    ).all():
        add(sid, d)

    for sid, _, _ in subjects:
        span = semesters_span(code[sid], days.get(sid, []))
        bind.execute(
            sa.text("UPDATE subjects SET first_semester = :a, last_semester = :b WHERE id = :id"),
            {"a": span[0] if span else None, "b": span[1] if span else None, "id": sid},
        )


def downgrade() -> None:
    # Пересчёт семестров и перенос заданий на базовые предметы не откатываются
    if "parent_id" in _columns("subjects"):
        op.drop_index("ix_subjects_parent_id", table_name="subjects")
        op.drop_column("subjects", "parent_id")
