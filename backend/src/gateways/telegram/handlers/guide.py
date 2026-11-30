"""/guide — коротко, как устроена Nexora (#158).

Одно сообщение: три шага сверху, темы — раскрывающимися блоками. Человек открывает
только то, что ему нужно, и не листает экраны кнопками.
"""

from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from src.gateways.telegram import rich
from src.gateways.telegram.ui import button
from src.shared.emoji import ic

router = Router(name="guide")

SITE_URL = "https://nexora.digitaldrugs.tech"

# (ключ, иконка, заголовок, содержимое)
SECTIONS: list[tuple[str, str, str, str]] = [
    (
        "group",
        "group",
        "Группа и староста",
        "<p>Всё в Nexora крутится вокруг группы: расписание, задания, очередь на сдачу.</p><ul>"
        "<li><b>Вступить</b> — /settings → «Указать группу», номер как на rasp.dmami.ru.</li>"
        "<li><b>Первый из группы</b> создаёт её и становится старостой.</li>"
        "<li><b>Остальные</b> подают заявку — староста подтверждает её на сайте и видит, "
        "кто это в Telegram. Так в группу не попадут чужие.</li>"
        "<li>Староста может назначить помощника. Если старосты нет — его назначит модератор.</li>"
        "<li>Группа у человека одна. <b>Сменить</b> — напишите номер новой в /settings; "
        "личные события переедут с вами.</li>"
        "<li><b>Выйти</b> — /settings → «Выйти из …».</li></ul>",
    ),
    (
        "schedule",
        "digest",
        "Расписание",
        "<p>Подтягивается с rasp.dmami.ru само, следить за сайтом Политеха не нужно.</p><ul>"
        "<li>/schedule — пары на сегодня, стрелками — другие дни.</li>"
        "<li>Сводку раз в день и напоминание перед парой можно включить в /notify. "
        "По умолчанию бот не присылает расписание сам.</li>"
        "<li>На сайте можно скрыть пару только для себя или добавить своё занятие.</li></ul>",
    ),
    (
        "tasks",
        "edit",
        "Задания",
        "<ul>"
        "<li>Задание добавляет любой участник — для всей группы или только для себя.</li>"
        "<li>Групповое задание подтверждают голосованием: если оно ошибочное, его оспорят.</li>"
        "<li>Свой прогресс отмечаете сами: нужно сделать → на проверке → зачтено.</li>"
        "<li>/deadlines — что скоро сдавать. За сутки и за 3 часа до срока бот напомнит, "
        "если не сдано.</li>"
        "<li>Можно переслать боту сообщение из чата группы — он предложит сделать "
        "из него задание.</li></ul>",
    ),
    (
        "queue",
        "queue",
        "Очередь на сдачу",
        "<ul>"
        "<li>Староста или помощник открывает очередь на пару и выбирает порядок: кто раньше "
        "записался, случайно, сначала младшие ЛР или сначала должники.</li>"
        "<li>/queue → «Записаться» → отметьте, какие ЛР сдаёте.</li>"
        "<li>Можно пропустить ход, уйти в конец или попросить того, кто впереди, "
        "поменяться местами — он решает сам.</li>"
        "<li>Отметка «сдал» сама прибавляет лабы в «Предметах».</li>"
        "<li>То же на сайте в разделе «Очереди».</li></ul>",
    ),
    (
        "subjects",
        "subject",
        "Предметы и допуск",
        "<p>На сайте в «Предметах» видно, сколько работ сдано по каждому предмету и хватает ли "
        "их для допуска. Сколько лаб нужно для допуска, задаёт староста.</p>",
    ),
    (
        "site",
        "web",
        "Сайт и бот",
        "<p>Данные общие: что сделали в боте, видно на сайте, и наоборот.</p><ul>"
        "<li><b>Бот</b> — быстрые действия и уведомления.</li>"
        "<li><b>Сайт</b> — доска заданий, неделя расписания, предметы, управление группой.</li>"
        "</ul><p>Вход на сайт — через этого бота, без паролей.</p>",
    ),
]


def guide_text(open_key: str | None = None) -> str:
    details = "".join(
        f"<details{' open' if key == open_key else ''}>"
        f"<summary>{ic(icon)} {title}</summary>{body}</details>"
        for key, icon, title, body in SECTIONS
    )
    return (
        f"<h3>{ic('help')} Как работает Nexora</h3>"
        "<ol>"
        "<li>Указываете группу — подтягивается расписание.</li>"
        "<li>Староста подтверждает, что вы из группы.</li>"
        "<li>Группа вместе ведёт задания и дедлайны, бот напоминает.</li>"
        "</ol>"
        f"{details}"
    )


def guide_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [button("Указать группу", "group", callback_data="settings:group")],
            [button("Открыть сайт", "web", url=SITE_URL)],
        ]
    )


@router.message(Command("guide"))
async def cmd_guide(message: Message) -> None:
    await rich.answer(message, guide_text(), guide_keyboard())


# «Как это работает» на других экранах и старые кнопки тем — guide:<тема>
@router.callback_query(F.data.startswith("guide:"))
async def callback_guide(callback: CallbackQuery) -> None:
    key = (callback.data or "").split(":", 1)[1]
    await callback.answer()
    await rich.show(callback, guide_text(open_key=key), guide_keyboard())
