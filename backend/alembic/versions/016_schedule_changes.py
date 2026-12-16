"""Изменения расписания (#41).

Таблица schedule_changes: что поменялось в расписании группы — новая, убранная,
отменённая, перенесённая, изменённая пара или снятая отмена. Пишется при
синхронизации с rasp.dmami.ru и при изменениях участников группы (кто и в какой
роли — author_*). По ней сайт показывает историю, предупреждение на главной
и отметку на паре.

Revision ID: 016
Revises: 015
"""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from alembic import op

revision: str = "016"
down_revision: str | None = "015"
branch_labels: str | Sequence[str] | None = None
depends_on: str | None = None

TABLE = "schedule_changes"
INDEX = "ix_schedule_changes_group_date"


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if TABLE in _tables():
        return
    op.create_table(
        TABLE,
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "group_id",
            UUID(as_uuid=True),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("entry_id", UUID(as_uuid=True)),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column(
            "author_id", UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")
        ),
        sa.Column("author_name", sa.String(255)),
        sa.Column("author_role", sa.String(32)),
        sa.Column("lesson_date", sa.Date(), nullable=False),
        sa.Column("pair_number", sa.Integer(), nullable=False),
        sa.Column("start_time", sa.Time(), nullable=False),
        sa.Column("subject", sa.String(255), nullable=False),
        sa.Column("before", JSONB(), nullable=False, server_default="{}"),
        sa.Column("after", JSONB(), nullable=False, server_default="{}"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(INDEX, TABLE, ["group_id", "lesson_date"])


def downgrade() -> None:
    if TABLE in _tables():
        op.drop_index(INDEX, table_name=TABLE)
        op.drop_table(TABLE)
