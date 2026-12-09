"""Уведомления в боте (#32): мастер настройки, экран /notify и кнопки под уведомлениями.

Мастер — одно сообщение, которое меняется на месте: что присылать → время сводки →
за сколько минут до пары → тихие часы. На каждом шаге можно выйти: уже выбранное сохранено.
"""

from __future__ import annotations

import logging
import uuid

from aiogram import F, Router
from aiogram.enums import ButtonStyle
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.filters.callback_data import CallbackData
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from src.core.models.notification import NotificationType as T
from src.core.services import class_reminder as cr
from src.core.services import notify_prefs as np
from src.gateways.telegram import rich
from src.gateways.telegram.deps import get_session
from src.shared.emoji import ic, icon_id

logger = logging.getLogger(__name__)
router = Router(name="notify")


class WizCb(CallbackData, prefix="wiz"):
    step: str
    value: str


class SetCb(CallbackData, prefix="ns"):
    key: str
    value: str


class MuteCb(CallbackData, prefix="mute"):
    type: str


class DoneCb(CallbackData, prefix="done"):
    assignment: str  # uuid.hex: 32 символа, с запасом до лимита callback_data в 64 байта


class UndoneCb(CallbackData, prefix="undone"):
    assignment: str


class ForgetCb(CallbackData, prefix="forget"):
    """«Не напоминать об этом задании» (forget=1) и «Вернуть» (forget=0)."""

    assignment: str
    forget: int


def deadline_keyboard(assignment_hex: str) -> InlineKeyboardMarkup:
    """Под напоминанием о сроке: сдать, открыть на сайте, не напоминать про это задание."""
    from src.gateways.telegram.ui import site_button

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="Сдал",
                    style=ButtonStyle.SUCCESS,
                    icon_custom_emoji_id=icon_id("done"),
                    callback_data=DoneCb(assignment=assignment_hex).pack(),
                ),
                site_button(
                    "Открыть на сайте", f"/assignments?task={uuid.UUID(hex=assignment_hex)}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="Не напоминать об этом задании",
                    icon_custom_emoji_id=icon_id("mute"),
                    callback_data=ForgetCb(assignment=assignment_hex, forget=1).pack(),
                )
            ],
        ]
    )


def _reminder_text(message: Message) -> str:
    """Исходный текст напоминания: всё, что дописали после него, отделено пустой строкой."""
    return (message.html_text or "").split("\n\n")[0]


# ─── Данные ───


class Prefs:
    """Срез настроек одного пользователя."""

    def __init__(self, saved: dict[T, bool], settings: dict[str, object]) -> None:
        self.saved = saved
        self.settings = settings

    def on(self, ntype: T) -> bool:
        return np.is_enabled(self.saved, ntype)

    @property
    def digest_time(self) -> str:
        return np.digest_time(self.settings)

    @property
    def quiet(self) -> str:
        return np.quiet(self.settings)

    @property
    def minutes(self) -> int:
        return cr.reminder_minutes(self.settings)

    @property
    def breaks(self) -> bool:
        return np.breaks_only(self.settings)

    @property
    def queue_open(self) -> bool:
        return self.on(T.QUEUE)


async def load_prefs(tg_id: int) -> Prefs | None:
    from src.core.repositories.notification import NotificationPreferenceRepository
    from src.core.repositories.user import UserRepository

    async with get_session() as session:
        user = await UserRepository(session).get_by_identity("telegram", str(tg_id))
        if not user:
            return None
        rows = await NotificationPreferenceRepository(session).get_user_preferences(user.id)
        return Prefs({p.type: p.enabled for p in rows}, dict(user.settings or {}))


async def save_prefs(
    tg_id: int,
    toggles: dict[T, bool] | None = None,
    *,
    minutes: int | None = None,
    **notify: object,
) -> bool:
    """Сохранить переключатели и users.settings. False — пользователь не найден."""
    from src.core.repositories.notification import NotificationPreferenceRepository
    from src.core.repositories.user import UserRepository

    async with get_session() as session:
        user = await UserRepository(session).get_by_identity("telegram", str(tg_id))
        if not user:
            return False
        repo = NotificationPreferenceRepository(session)
        for ntype, enabled in (toggles or {}).items():
            await repo.upsert_preference(user.id, ntype, enabled)
        settings = dict(user.settings or {})
        if minutes in cr.MINUTES_CHOICES:
            settings[cr.SETTINGS_KEY] = minutes
        if notify:
            settings = np.with_notify(settings, **notify)
        user.settings = settings
        await session.commit()
        return True


# ─── Мастер ───


def wizard_button(text: str = "Настроить уведомления") -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=text,
        style=ButtonStyle.PRIMARY,
        icon_custom_emoji_id=icon_id("class"),
        callback_data=WizCb(step="start", value="-").pack(),
    )


def _wiz(step: str, value: str) -> str:
    return WizCb(step=step, value=value).pack()


def _btn(
    text: str, data: str, *, primary: bool = False, icon: str | None = None
) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=text,
        callback_data=data,
        style=ButtonStyle.PRIMARY if primary else None,
        icon_custom_emoji_id=icon_id(icon) if icon else None,
    )


def _steps(p: Prefs | None) -> int:
    """Сколько шагов в мастере при выбранном наборе: «что присылать» + тишина + доп. вопросы."""
    if p is None:
        return 2
    return 2 + p.on(T.DIGEST) + p.on(T.CLASS_REMINDER)


def _head(step: int, total: int, title: str, icon: str) -> str:
    return f"<h3>{ic(icon)} {title}</h3><p><i>Шаг {step} из {total}</i></p>"


def wizard_mode() -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"<h3>{ic('class')} Что присылать</h3>"
        "<p><i>Шаг 1 · потом можно поменять в /notify</i></p>"
        "<table compact>"
        f"<tr><td>{ic('deadline')} <b>Только важное</b></td>"
        "<td>Дедлайн по заданию, которое вы ещё не сдали: за сутки и за 3 часа</td></tr>"
        f"<tr><td>{ic('digest')} <b>Важное и сводка</b></td>"
        "<td>Плюс одно сообщение в день: пары и ближайшие дедлайны</td></tr>"
        f"<tr><td>{ic('class')} <b>Всё</b></td>"
        "<td>Плюс напоминание перед каждой парой — с аудиторией или ссылкой на вебинар</td></tr>"
        "</table>"
        "<footer>Расписание всегда под рукой: /schedule</footer>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [_btn("Только важное", _wiz("mode", "quiet"), primary=True, icon="deadline")],
            [_btn("Важное и сводка", _wiz("mode", "digest"), icon="digest")],
            [_btn("Всё", _wiz("mode", "all"), icon="class")],
        ]
    )
    return text, kb


def wizard_time(total: int) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"{_head(2, total, 'Когда присылать сводку', 'digest')}"
        "<p>Утром — пары на сегодня. Вечером — на завтра, чтобы с вечера знать, "
        "к которой паре вставать.</p>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _btn("Утром, 07:30", _wiz("time", "0730"), icon="morning"),
                _btn("Вечером, 20:00", _wiz("time", "2000"), primary=True, icon="quiet"),
            ],
            [_btn("Вечером, 21:00", _wiz("time", "2100"), icon="quiet")],
        ]
    )
    return text, kb


def wizard_remind(total: int) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"{_head(3, total, 'Напоминание перед парой', 'class')}"
        "<p>За сколько минут? В сообщении будет аудитория, а для онлайн-пары — ссылка.</p>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _btn(f"За {m} минут", _wiz("remind", str(m)), primary=m == cr.DEFAULT_MINUTES)
                for m in cr.MINUTES_CHOICES
            ]
        ]
    )
    return text, kb


def wizard_quiet(total: int) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"{_head(total, total, 'Когда не беспокоить', 'quiet')}"
        "<p>В эти часы бот молчит совсем. Напоминание за 3 часа, если попадёт на ночь, "
        "не придёт — но за сутки вы о дедлайне уже узнаете.</p>"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                _btn("23:00–08:00", _wiz("quiet", "23-8"), primary=True),
                _btn("00:00–09:00", _wiz("quiet", "0-9")),
            ],
            [_btn("Писать в любое время", _wiz("quiet", "off"))],
        ]
    )
    return text, kb


def summary(p: Prefs) -> str:
    def line(icon: str, name: str, value: str) -> str:
        return f"<tr><td>{ic(icon)} <b>{name}</b></td><td>{value}</td></tr>"

    deadline = "за сутки и за 3 часа, если не сдано" if p.on(T.DEADLINE) else "выключены"
    if p.on(T.DIGEST):
        day = "пары на сегодня" if p.digest_time in np.MORNING_TIMES else "пары на завтра"
        digest = f"каждый день в {np.format_digest_time(p.digest_time)}, {day}"
    else:
        digest = "выключена"
    remind = f"за {p.minutes} минут" if p.on(T.CLASS_REMINDER) else "выключено"
    quiet = "нет" if p.quiet == "off" else np.format_quiet(p.quiet)
    rows = [
        line("deadline", "Дедлайны", deadline),
        line("queue", "Очередь", "когда открыли" if p.queue_open else "только когда подходит ваша"),
        line("digest", "Сводка", digest),
        line("class", "Перед парой", remind),
        line("time", "Только на переменах", "да" if p.breaks else "нет"),
        line("quiet", "Тишина", quiet),
    ]
    return "<table compact striped>" + "".join(rows) + "</table>"


def wizard_done(p: Prefs) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"<h3>{ic('done')} Уведомления настроены</h3>"
        f"{summary(p)}"
        "<footer>Начнут мешать — под каждым уведомлением есть кнопка, чтобы выключить "
        "именно его. Всё остальное — в /notify</footer>"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[_btn("Изменить", _set("open", "-"))]])
    return text, kb


@router.callback_query(WizCb.filter())
async def on_wizard(callback: CallbackQuery, callback_data: WizCb) -> None:
    tg_id = callback.from_user.id
    step, value = callback_data.step, callback_data.value
    view: tuple[str, InlineKeyboardMarkup]

    if step == "start":
        if await load_prefs(tg_id) is None:
            await callback.answer("Сначала войдите через /start", show_alert=True)
            return
        # Мастер — отдельным сообщением: сообщение с кнопкой (например, «заявка отправлена»)
        # должно остаться в чате как было, только без уже нажатой кнопки.
        await callback.answer()
        if isinstance(callback.message, Message):
            await _drop_button(callback.message, callback.data or "")
            text, kb = wizard_mode()
            await rich.answer(callback.message, text, kb)
        return
    elif step == "mode" and value in np.PRESETS:
        await save_prefs(tg_id, np.PRESETS[value])
        p = await load_prefs(tg_id)
        total = _steps(p)
        view = wizard_quiet(total) if value == "quiet" else wizard_time(total)
    elif step == "time" and value in np.DIGEST_TIMES:
        await save_prefs(tg_id, digest_time=value)
        p = await load_prefs(tg_id)
        total = _steps(p)
        view = wizard_remind(total) if p and p.on(T.CLASS_REMINDER) else wizard_quiet(total)
    elif step == "remind" and value.isdigit():
        await save_prefs(tg_id, minutes=int(value))
        view = wizard_quiet(_steps(await load_prefs(tg_id)))
    elif step == "quiet" and value in np.QUIET_CHOICES:
        await save_prefs(tg_id, quiet=value, setup=True)
        p = await load_prefs(tg_id)
        if p is None:
            await callback.answer()
            return
        view = wizard_done(p)
    else:
        await callback.answer()
        return

    await callback.answer()
    await _show(callback, *view)


# ─── Экран /notify ───


def _set(key: str, value: str) -> str:
    return SetCb(key=key, value=value).pack()


def open_settings_button() -> InlineKeyboardButton:
    return _btn("Уведомления", _set("open", "1"), icon="class")


def _toggle(name: str, key: str, on: bool, icon: str) -> InlineKeyboardButton:
    return _btn(f"{name}: {'вкл' if on else 'выкл'}", _set(key, str(int(not on))), icon=icon)


def _choice(label: str, data: str, selected: bool) -> InlineKeyboardButton:
    return _btn(f"· {label} ·" if selected else label, data)


def settings_view(p: Prefs) -> tuple[str, InlineKeyboardMarkup]:
    text = (
        f"<h3>{ic('class')} Уведомления</h3>"
        f"{summary(p)}"
        "<footer>Расписание, задания и очереди — на сайте</footer>"
    )
    rows: list[list[InlineKeyboardButton]] = [
        [_toggle("Дедлайны", "deadline", p.on(T.DEADLINE), "deadline")],
        [_toggle("Очередь открыта", "queue_open", p.queue_open, "queue")],
        [_toggle("Сводка", "digest", p.on(T.DIGEST), "digest")],
    ]
    if p.on(T.DIGEST):
        rows.append(
            [
                _choice(np.format_digest_time(t), _set("time", t), t == p.digest_time)
                for t in np.DIGEST_TIMES
            ]
        )
    rows.append([_toggle("Перед парой", "remind", p.on(T.CLASS_REMINDER), "class")])
    if p.on(T.CLASS_REMINDER):
        rows.append(
            [
                _choice(f"за {m} мин", _set("minutes", str(m)), m == p.minutes)
                for m in cr.MINUTES_CHOICES
            ]
        )
    rows.append([_toggle("Только на переменах", "breaks", p.breaks, "time")])
    rows.append(
        [
            _choice(
                "Без тишины" if q == "off" else "Тишина " + np.format_quiet(q).replace(":00", ""),
                _set("quiet", q),
                q == p.quiet,
            )
            for q in np.QUIET_CHOICES
        ]
    )
    rows += [
        [wizard_button("Настроить заново")],
        [_btn("‹ Назад", "settings:menu")],
    ]
    return text, InlineKeyboardMarkup(inline_keyboard=rows)


_TOGGLES = {
    "deadline": T.DEADLINE,
    "digest": T.DIGEST,
    "remind": T.CLASS_REMINDER,
    "queue_open": T.QUEUE,
}


@router.callback_query(SetCb.filter())
async def on_setting(callback: CallbackQuery, callback_data: SetCb) -> None:
    tg_id = callback.from_user.id
    key, value = callback_data.key, callback_data.value
    ok = True
    if key in _TOGGLES and value in ("0", "1"):
        ok = await save_prefs(tg_id, {_TOGGLES[key]: value == "1"})
    elif key == "time" and value in np.DIGEST_TIMES:
        ok = await save_prefs(tg_id, digest_time=value)
    elif key == "minutes" and value.isdigit():
        ok = await save_prefs(tg_id, minutes=int(value))
    elif key == "quiet" and value in np.QUIET_CHOICES:
        ok = await save_prefs(tg_id, quiet=value)
    elif key == "breaks" and value in ("0", "1"):
        ok = await save_prefs(tg_id, **{key: value == "1"})
    elif key != "open":
        await callback.answer()
        return

    p = await load_prefs(tg_id) if ok else None
    if p is None:
        await callback.answer("Сначала войдите через /start", show_alert=True)
        return
    await callback.answer("Сохранено" if key != "open" else None)
    await _show(callback, *settings_view(p))


async def _open_settings(callback: CallbackQuery) -> None:
    p = await load_prefs(callback.from_user.id)
    if p is None:
        await callback.answer("Сначала войдите через /start", show_alert=True)
        return
    await callback.answer()
    await _show(callback, *settings_view(p))


# Старые кнопки «reminder:*» в уже отправленных сообщениях ведут на новый экран.
@router.callback_query(F.data == "settings:notifications")
@router.callback_query(F.data.startswith("reminder:"))
async def on_open_settings(callback: CallbackQuery) -> None:
    await _open_settings(callback)


@router.message(Command("notify"))
async def cmd_notify(message: Message) -> None:
    if not message.from_user:
        return
    p = await load_prefs(message.from_user.id)
    if p is None:
        await message.answer("Сначала войдите в Nexora: /start")
        return
    text, kb = settings_view(p) if np.is_setup_done(p.settings) else wizard_mode()
    await rich.answer(message, text, kb)


# ─── Кнопки под уведомлениями ───


_MUTED = {
    T.DEADLINE.value: "Больше не напоминаю о дедлайнах.",
    T.DIGEST.value: "Сводку больше не присылаю.",
    T.CLASS_REMINDER.value: "Перед парами больше не напоминаю.",
}

# Кнопка под уведомлением называет, что именно выключится.
MUTE_LABELS = {
    T.DEADLINE: "Не напоминать о дедлайнах",
    T.DIGEST: "Не присылать сводку",
    T.CLASS_REMINDER: "Не напоминать о парах",
}


@router.callback_query(MuteCb.filter())
async def on_mute(callback: CallbackQuery, callback_data: MuteCb) -> None:
    try:
        ntype = T(callback_data.type)
    except ValueError:
        await callback.answer()
        return
    if not await save_prefs(callback.from_user.id, {ntype: False}):
        await callback.answer("Сначала войдите через /start", show_alert=True)
        return
    await callback.answer(
        f"{_MUTED.get(ntype.value, 'Выключил.')} Вернуть — /notify", show_alert=True
    )
    if isinstance(callback.message, Message):
        await callback.message.edit_reply_markup(reply_markup=None)


@router.callback_query(DoneCb.filter())
async def on_done(callback: CallbackQuery, callback_data: DoneCb) -> None:
    from sqlalchemy import select

    from src.core.models.assignment import TaskState, TaskStatus
    from src.core.models.group import Student
    from src.core.repositories.user import UserRepository
    from src.core.services.assignment import AssignmentService
    from src.shared.exceptions import AppException

    try:
        assignment_id = uuid.UUID(hex=callback_data.assignment)
    except ValueError:
        await callback.answer()
        return
    try:
        async with get_session() as session:
            user = await UserRepository(session).get_by_identity(
                "telegram", str(callback.from_user.id)
            )
            if not user:
                await callback.answer("Сначала войдите через /start", show_alert=True)
                return
            # «Сдал» = на проверке; «Зачтено» ставят на сайте, его не трогаем
            current = await session.scalar(
                select(TaskStatus.state)
                .join(Student, Student.id == TaskStatus.student_id)
                .where(Student.user_id == user.id, TaskStatus.assignment_id == assignment_id)
            )
            if current != TaskState.DONE:
                await AssignmentService(session).update_task_status(
                    user.id, assignment_id, TaskState.REVIEW
                )
    except AppException:
        await callback.answer("Задание не найдено или вы уже не в группе", show_alert=True)
        return
    await callback.answer("Отмечено: на проверке")
    if isinstance(callback.message, Message) and callback.message.html_text:
        undo = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Снять отметку",
                        callback_data=UndoneCb(assignment=callback_data.assignment).pack(),
                    )
                ]
            ]
        )
        await callback.message.edit_text(
            f"{_reminder_text(callback.message)}\n\n{ic('done')} <i>На проверке — на сайте так же. "
            "Больше не напомню.</i>",
            reply_markup=undo,
        )


async def _set_state(callback: CallbackQuery, assignment_hex: str, state: object) -> bool:
    from src.core.repositories.user import UserRepository
    from src.core.services.assignment import AssignmentService
    from src.shared.exceptions import AppException

    try:
        async with get_session() as session:
            user = await UserRepository(session).get_by_identity(
                "telegram", str(callback.from_user.id)
            )
            if not user:
                await callback.answer("Сначала войдите через /start", show_alert=True)
                return False
            await AssignmentService(session).update_task_status(
                user.id,
                uuid.UUID(hex=assignment_hex),
                state,  # type: ignore[arg-type]
            )
    except (AppException, ValueError):
        await callback.answer("Задание не найдено или вы уже не в группе", show_alert=True)
        return False
    return True


@router.callback_query(UndoneCb.filter())
async def on_undone(callback: CallbackQuery, callback_data: UndoneCb) -> None:
    from src.core.models.assignment import TaskState

    if not await _set_state(callback, callback_data.assignment, TaskState.TODO):
        return
    await callback.answer("Отметка снята")
    if isinstance(callback.message, Message) and callback.message.html_text:
        await callback.message.edit_text(
            _reminder_text(callback.message),
            reply_markup=deadline_keyboard(callback_data.assignment),
        )


@router.callback_query(ForgetCb.filter())
async def on_forget(callback: CallbackQuery, callback_data: ForgetCb) -> None:
    prefs = await load_prefs(callback.from_user.id)
    if prefs is None:
        await callback.answer("Сначала войдите через /start", show_alert=True)
        return
    muted = np.muted_assignments(prefs.settings)
    if callback_data.forget:
        muted.add(callback_data.assignment)
    else:
        muted.discard(callback_data.assignment)
    await save_prefs(callback.from_user.id, muted=sorted(muted))
    await callback.answer()
    if not (isinstance(callback.message, Message) and callback.message.html_text):
        return
    original = _reminder_text(callback.message)
    if callback_data.forget:
        back = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Вернуть",
                        callback_data=ForgetCb(
                            assignment=callback_data.assignment, forget=0
                        ).pack(),
                    )
                ]
            ]
        )
        await callback.message.edit_text(
            f"{original}\n\n{ic('mute')} <i>Про это задание больше не напомню.</i>",
            reply_markup=back,
        )
    else:
        await callback.message.edit_text(
            original, reply_markup=deadline_keyboard(callback_data.assignment)
        )


async def _drop_button(message: Message, data: str) -> None:
    """Убрать из сообщения нажатую кнопку, остальные оставить."""
    markup = message.reply_markup
    if not isinstance(markup, InlineKeyboardMarkup):
        return
    rows = [[b for b in row if b.callback_data != data] for row in markup.inline_keyboard]
    rows = [row for row in rows if row]
    try:
        await message.edit_reply_markup(
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows) if rows else None
        )
    except TelegramBadRequest:
        logger.debug("edit_reply_markup failed", exc_info=True)


async def _show(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
    await rich.show(callback, text, markup)
