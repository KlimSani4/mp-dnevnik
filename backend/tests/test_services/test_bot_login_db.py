"""Вход на сайт через бота: только из бота и только после подтверждения."""

import json
from collections.abc import AsyncIterator
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from src.api.app import create_app
from src.core.models.base import Base
from src.core.models.user import Identity
from src.core.services.auth import BotLoginError, complete_bot_login
from tests.conftest import TEST_DATABASE_URL


class FakeRedis:
    def __init__(self) -> None:
        self.data: dict[str, str] = {}

    async def get(self, key: str) -> str | None:
        return self.data.get(key)

    async def ttl(self, key: str) -> int:  # noqa: ARG002
        return 600

    async def set(
        self,
        key: str,
        value: str,
        ex: int | None = None,  # noqa: ARG002
        xx: bool = False,
    ) -> None:
        if xx and key not in self.data:
            return
        self.data[key] = value


@pytest.fixture
async def maker() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    eng: AsyncEngine = create_async_engine(TEST_DATABASE_URL)
    try:
        async with eng.begin() as conn:
            await conn.run_sync(Base.metadata.drop_all)
            await conn.run_sync(Base.metadata.create_all)
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"PostgreSQL недоступна: {e}")
    yield async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
    await eng.dispose()


def test_no_public_internal_routes() -> None:
    """Раньше /api/v1/internal/auth/complete без авторизации выдавал вход по telegram_id."""
    paths = {getattr(r, "path", "") for r in create_app().routes}
    assert not [p for p in paths if p.startswith("/api/v1/internal")]


async def test_complete_bot_login(maker: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    redis = FakeRedis()
    monkeypatch.setattr("src.shared.redis.get_redis", lambda: _aw(redis))
    redis.data["auth_token:tok1234567890abcdef"] = json.dumps({"status": "pending"})

    async with maker() as s:
        await complete_bot_login(s, "tok1234567890abcdef", telegram_id="777", first_name="Аня")
    stored = json.loads(redis.data["auth_token:tok1234567890abcdef"])
    assert stored["status"] == "complete" and stored["access_token"]
    async with maker() as s:
        assert (await s.execute(select(Identity).where(Identity.external_id == "777"))).scalar_one()

    # Повторно и с неизвестным токеном — отказ
    for token in ("tok1234567890abcdef", "unknown-token-000000"):
        async with maker() as s:
            with pytest.raises(BotLoginError):
                await complete_bot_login(s, token, telegram_id="888")


async def _aw(value: Any) -> Any:
    return value
