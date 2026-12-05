"""Start and registration handlers."""

import logging
import re

import httpx
from aiogram import Router
from aiogram.filters import Command, CommandStart
from aiogram.types import InlineKeyboardMarkup, Message

from src.core.services.auth import AuthService
from src.gateways.telegram import rich
from src.gateways.telegram.deps import get_session
from src.gateways.telegram.handlers.notify import wizard_button
from src.gateways.telegram.rich import esc
from src.gateways.telegram.ui import button
from src.shared.emoji import ic

logger = logging.getLogger(__name__)
router = Router(name="start")

SITE_URL = "https://nexora.digitaldrugs.tech"

# Команды в меню бота (set_my_commands при старте) и в /help (#158)
COMMANDS: list[tuple[str, str]] = [
    ("schedule", "расписание на сегодня"),
    ("deadlines", "ближайшие дедлайны"),
    ("queue", "очередь на сдачу лабораторных"),
    ("notify", "что и когда присылать"),
    ("settings", "группа и аккаунт"),
    ("guide", "как работает Nexora"),
    ("help", "список команд"),
]

_COMMAND_ICONS = {
    "schedule": "digest",
    "deadlines": "deadline",
    "queue": "queue",
    "notify": "class",
    "settings": "settings",
    "guide": "help",
}
HOME_COMMANDS = [(_COMMAND_ICONS[c], c, d) for c, d in COMMANDS if c in _COMMAND_ICONS]

# В меню Telegram — одна команда. Остальные работают, если их набрать, но бот не
# повторяет сайт: смотреть расписание, задания и очереди — в мини-аппе (#32).
MENU: list[tuple[str, str]] = [("start", "группа, уведомления, открыть Nexora")]

# Auth tokens are URL-safe base64 strings (no special chars except - and _)
_AUTH_TOKEN_RE = re.compile(r"^[A-Za-z0-9_\-]{16,}$")

# Internal base URL — same process, loopback call
_INTERNAL_BASE = "http://127.0.0.1:8000/api/v1/internal"


@router.message(CommandStart())
async def cmd_start(message: Message) -> None:
    """Handle /start command - welcome and registration, or auth token completion."""
    tg_user = message.from_user
    if not tg_user:
        return

    # Check for auth token payload: /start <token>
    text = message.text or ""
    parts = text.split(maxsplit=1)
    token_arg = parts[1].strip() if len(parts) > 1 else ""

    # Ссылка-приглашение в группу: t.me/<бот>?start=join_<токен> (#147)
    invite = token_arg[len("join_") :] if token_arg.startswith("join_") else None

    if token_arg and not invite and _AUTH_TOKEN_RE.match(token_arg):
        # Bot-based auth flow
        try:
            async with httpx.AsyncClient(timeout=10) as http:
                resp = await http.post(
                    f"{_INTERNAL_BASE}/auth/complete",
                    json={
                        "token": token_arg,
                        "telegram_id": str(tg_user.id),
                        "username": tg_user.username,
                        "first_name": tg_user.first_name,
                        "last_name": tg_user.last_name,
                    },
                )
            if resp.status_code == 200:
                await message.answer(
                    f"Привет, {tg_user.first_name}!\n\n"
                    "Авторизация прошла успешно. Вернитесь на сайт — страница обновится автоматически.",
                    parse_mode="HTML",
                )
            elif resp.status_code == 404:
                await message.answer(
                    "Ссылка для входа устарела или уже использована. Запросите новую на сайте."
                )
            else:
                logger.warning(
                    "Internal auth/complete returned %s: %s", resp.status_code, resp.text
                )
                await message.answer("Не удалось завершить авторизацию. Попробуйте ещё раз.")
        except Exception as e:
            logger.exception("Bot auth complete failed: %s", e)
            await message.answer("Произошла ошибка при авторизации. Попробуйте позже.")
        return

    # Regular /start — register/greet
    try:
        async with get_session() as session:
            auth_service = AuthService(session)
            user = await auth_service.register_from_bot(
                telegram_id=str(tg_user.id),
                username=tg_user.username,
                first_name=tg_user.first_name,
                last_name=tg_user.last_name,
            )
            await session.commit()
            logger.info(f"User registered: {user.id}")
    except Exception as e:
        logger.exception(f"Failed to register user: {e}")
        await message.answer(f"Ошибка регистрации: {e}")
        return

    if invite:
        await _join_by_invite(message, invite)
        return

    from src.gateways.telegram.handlers.settings import ROLE_TITLES, _my_groups

    groups = await _my_groups(tg_user.id) or []
    if groups:
        code, role, verified = groups[0]
        status = ROLE_TITLES.get(role, role) if verified else "заявка ждёт старосту"
        from src.gateways.telegram.handlers.notify import load_prefs, open_settings_button
        from src.gateways.telegram.ui import site_button

        prefs = await load_prefs(tg_user.id)
        welcome_text = (
            f"<h3>{ic('home')} Nexora</h3>"
            "<table compact>"
            f"<tr><td>{ic('group')} <b>Группа</b></td><td>{esc(code)} · {status}</td></tr>"
            + (
                f"<tr><td>{ic('class')} <b>Присылаю</b></td><td>{sending(prefs)}</td></tr>"
                if prefs
                else ""
            )
            + "</table>"
            "<p>Расписание, задания и очереди — в Nexora. Сюда приходит только то, "
            "что вы включили.</p>"
        )
        setup = [] if await _setup_done(tg_user.id) else [[wizard_button()]]
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [site_button("Открыть Nexora", icon="home"), open_settings_button()],
                *setup,
            ]
        )
    else:
        welcome_text = (
            f"<h3>Привет, {esc(tg_user.first_name)}</h3>"
            "<p><b>Nexora</b> — расписание, задания и дедлайны группы Московского Политеха "
            "в одном месте.</p>"
            "<ol>"
            "<li>Укажите группу — расписание подтянется само.</li>"
            "<li>Староста подтвердит, что вы из группы. Если вы первый — станете старостой.</li>"
            "<li>Дальше бот пишет только по делу: напомнит о дедлайнах. Остальное — по запросу.</li>"
            "</ol>"
        )
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    button(
                        "Указать группу", "group", callback_data="settings:group", style="primary"
                    )
                ],
                [button("Как это работает", "help", callback_data="guide:menu")],
            ]
        )

    await rich.answer(message, welcome_text, keyboard)


async def _join_by_invite(message: Message, token: str) -> None:
    """Заявка в группу по QR или ссылке-приглашению (#147).

    Дальше — тот же путь, что при вводе номера группы: заявка старосте или
    предложение сменить группу, если человек уже в другой (#162).
    """
    from src.core.services.group import GroupService
    from src.gateways.telegram.handlers.callbacks import _join
    from src.shared.exceptions import NotFoundError

    tg_user = message.from_user
    if not tg_user:
        return
    try:
        async with get_session() as session:
            code = await GroupService(session).group_code_by_invite(token)
    except NotFoundError:
        await message.answer(
            "Ссылка-приглашение устарела: староста её сбросил. Попросите новую "
            "или укажите группу вручную — /settings."
        )
        return
    text, markup, _ = await _join(tg_user.id, code, joined_via="invite")
    await rich.answer(message, text, markup)


def sending(p: object) -> str:
    """Что и когда присылаю — одной строкой для /start."""
    from src.core.models.notification import NotificationType as T
    from src.gateways.telegram.handlers.notify import Prefs

    assert isinstance(p, Prefs)
    what = [
        name
        for name, on in (
            ("дедлайны", p.on(T.DEADLINE)),
            ("открытие очереди", p.queue_open),
            ("сводку", p.on(T.DIGEST)),
            ("перед парой", p.on(T.CLASS_REMINDER)),
        )
        if on
    ]
    when = "только на переменах" if p.breaks else "в любое время, кроме тишины"
    return f"{', '.join(what) or 'ничего'}; {when}"


async def _setup_done(tg_id: int) -> bool:
    from src.core.services.notify_prefs import is_setup_done
    from src.gateways.telegram.handlers.notify import load_prefs

    p = await load_prefs(tg_id)
    return p is None or is_setup_done(p.settings)


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    """/help — команды и куда идти дальше."""
    rows = "".join(f"<tr><td>/{c}</td><td>{d}</td></tr>" for c, d in COMMANDS)
    await rich.answer(
        message,
        f"<h3>Команды</h3><table compact striped>{rows}</table>"
        "<footer>Как всё устроено — /guide. Вопрос или ошибка — Настройки → «Поддержка» "
        "на сайте.</footer>",
        InlineKeyboardMarkup(
            inline_keyboard=[[button("Как это работает", "help", callback_data="guide:menu")]]
        ),
    )
