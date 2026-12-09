"""/settings: группа (вступить, создать, выйти) и уведомления (#157, #158)."""

from __future__ import annotations

from html import escape

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from src.gateways.telegram import rich
from src.gateways.telegram.deps import get_session
from src.gateways.telegram.ui import button
from src.shared.emoji import ic

router = Router(name="settings")

SITE_URL = "https://nexora.digitaldrugs.tech"

ROLE_TITLES = {
    "starosta": "староста",
    "deputy": "заместитель старосты",
    "assistant": "помощник старосты",
    "student": "студент",
}


async def _my_groups(tg_id: int) -> list[tuple[str, str, bool]] | None:
    """[(код, роль, подтверждён)] или None, если аккаунта ещё нет."""
    from src.core.repositories.group import StudentRepository
    from src.core.repositories.user import UserRepository

    async with get_session() as session:
        user = await UserRepository(session).get_by_identity("telegram", str(tg_id))
        if not user:
            return None
        students = await StudentRepository(session).get_user_students(user.id)
        return [(s.group.code, str(s.role), s.verified) for s in students]


def _group_line(code: str, role: str, verified: bool) -> str:
    if not verified:
        return f"<b>{escape(code)}</b> · заявка ждёт подтверждения старосты"
    return f"<b>{escape(code)}</b> · {ROLE_TITLES.get(role, role)}"


async def settings_view(tg_id: int, first_name: str) -> tuple[str, InlineKeyboardMarkup]:
    groups = await _my_groups(tg_id)
    if groups is None:
        return (
            "Сначала войдите в Nexora: /start",
            InlineKeyboardMarkup(inline_keyboard=[]),
        )
    rows: list[list[InlineKeyboardButton]] = []
    table = [f"<tr><td>{ic('teacher')} Вы</td><td>{escape(first_name)}</td></tr>"]
    note = ""
    if groups:
        table += [
            f"<tr><td>{ic('group')} Группа</td><td>{_group_line(*g)}</td></tr>" for g in groups
        ]
        for code, _, _ in groups:
            rows.append([button(f"Выйти из {code}", "leave", callback_data=f"group:leave:{code}")])
        rows.insert(0, [button("Другая группа", "refresh", callback_data="settings:group")])
    else:
        table.append(f"<tr><td>{ic('group')} Группа</td><td>не указана</td></tr>")
        note = "<p>Без группы нет расписания и заданий — укажите её первой.</p>"
        rows.insert(
            0,
            [button("Указать группу", "group", callback_data="settings:group", style="primary")],
        )
    rows += [
        [button("Уведомления", "class", callback_data="settings:notifications")],
        [button("Открыть сайт", "web", url=SITE_URL)],
        [button("Как это работает", "help", callback_data="guide:menu")],
    ]
    text = f"<h3>{ic('settings')} Настройки</h3><table compact>{''.join(table)}</table>{note}"
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command("settings"))
async def cmd_settings(message: Message) -> None:
    """/settings — текущая группа и что можно настроить."""
    user = message.from_user
    if not user:
        return
    text, keyboard = await settings_view(user.id, user.first_name)
    await rich.answer(message, text, keyboard)


@router.callback_query(F.data == "settings:menu")
async def callback_settings_menu(callback: CallbackQuery) -> None:
    await callback.answer()
    text, keyboard = await settings_view(callback.from_user.id, callback.from_user.first_name)
    await rich.show(callback, text, keyboard)


# ─── Выход из группы (#157) ───


@router.callback_query(F.data.startswith("group:leave:"))
async def callback_leave_ask(callback: CallbackQuery) -> None:
    code = (callback.data or "").split(":", 2)[2]
    groups = await _my_groups(callback.from_user.id) or []
    mine = next((g for g in groups if g[0] == code), None)
    await callback.answer()
    if not mine or not isinstance(callback.message, Message):
        return
    warn = ""
    if mine[1] == "starosta":
        warn = (
            "<p><b>Вы староста.</b> Роль перейдёт заместителю, если он есть; "
            "иначе нового старосту назначит модератор.</p>"
        )
    await rich.show(
        callback,
        f"<h3>{ic('leave')} Выйти из {escape(code)}?</h3>"
        "<p>Пропадут ваши отметки заданий, прогресс по предметам и правки пар этой группы. "
        "Личные события останутся. Вернуться можно, но заново через заявку старосте.</p>"
        f"{warn}",
        InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    button(
                        "Да, выйти", "leave", callback_data=f"group:leave!:{code}", style="danger"
                    ),
                    InlineKeyboardButton(text="Отмена", callback_data="settings:menu"),
                ]
            ]
        ),
    )


@router.callback_query(F.data.startswith("group:leave!:"))
async def callback_leave_confirm(callback: CallbackQuery) -> None:
    from src.core.repositories.user import UserRepository
    from src.core.services.group import GroupService
    from src.shared.exceptions import AppException

    code = (callback.data or "").split(":", 2)[2]
    try:
        async with get_session() as session:
            user = await UserRepository(session).get_by_identity(
                "telegram", str(callback.from_user.id)
            )
            if not user:
                await callback.answer("Сначала войдите через /start", show_alert=True)
                return
            await GroupService(session).leave_group(code, user.id)
    except AppException:
        await callback.answer("Вы уже не в этой группе", show_alert=True)
        return
    await callback.answer("Вы вышли из группы")
    if isinstance(callback.message, Message):
        await rich.show(
            callback,
            f"<p>Вы вышли из группы <b>{escape(code)}</b>.</p>"
            "<p>Чтобы вступить в другую — /settings → «Указать группу».</p>",
            InlineKeyboardMarkup(
                inline_keyboard=[
                    [button("Указать группу", "group", callback_data="settings:group")]
                ]
            ),
        )
