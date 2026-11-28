"""Набор кастомных эмодзи бота из иконок сайта.

Иконки те же, что в интерфейсе (frontend/.../assets/icons и пути из Icon.tsx), чтобы
бот и сайт выглядели одним продуктом. Глифы белые, набор с needs_repainting: Telegram
красит их в цвет текста, поэтому они читаются и в светлой, и в тёмной теме.

    python scripts/make_emoji.py render            # PNG 100×100 и превью в build/emoji
    python scripts/make_emoji.py upload            # создать или обновить набор, записать id

upload берёт TELEGRAM_BOT_TOKEN и EMOJI_OWNER_ID (Telegram id владельца набора) из
окружения. Id попадают в src/shared/emoji.json.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ICONS = ROOT.parent / "frontend/packages/desktop/src/assets/icons"
OUT = ROOT / "build/emoji"
IDS_FILE = ROOT / "src/shared/emoji.json"
CARD_ICONS = ROOT / "src/gateways/telegram/assets/icons"
SET_TITLE = "Nexora"
# Telegram не даёт занять имя удалённого набора снова, поэтому набор не удаляется,
# а пересобирается на месте.
SET_PREFIX = "nexora"

TILE = 100
GLYPH = 84  # глиф чуть меньше плитки — так он стоит в строке вровень с обычными эмодзи

# Пути в стиле Feather из Icon.tsx (24×24); у сайта для них нет отдельных файлов.
FEATHER = {
    "sun": "M12 17a5 5 0 1 0 0-10 5 5 0 0 0 0 10zM12 1v2M12 21v2M4.22 4.22l1.42 1.42"
    "M18.36 18.36l1.42 1.42M1 12h2M21 12h2M4.22 19.78l1.42-1.42M18.36 5.64l1.42-1.42",
    "moon": "M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z",
    "check": "M20 6L9 17l-5-5",
    "alert": "M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86"
    "a2 2 0 0 0-3.42 0zM12 9v4M12 17h.01",
    "link": "M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71M14 11a5 5 0 0 0"
    "-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71",
    "clipboard": "M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"
    "M9 2h6a1 1 0 0 1 1 1v2a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1z",
    "refresh": "M23 4v6h-6M1 20v-6h6M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36"
    "A9 9 0 0 0 20.49 15",
    "x": "M18 6L6 18M6 6l12 12",
    "plus": "M12 5v14M5 12h14",
    "arrow": "M5 12h14M12 5l7 7-7 7",
    "flame": "M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.07-2.14-.22-4.05 2-6 .5 2.5 2 "
    "4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.15.43-2.29 1-3a2.5 2.5 0 0 0 2.5 2.5z",
    "user": "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
    "logout": "M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4M16 17l5-5-5-5M21 12H9",
    "back": "M15 18l-6-6 6-6",
    "video": "M23 7l-7 5 7 5V7zM14 5H3a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h11a2 2 0 0 0 2-2V7"
    "a2 2 0 0 0-2-2z",
    "help": "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3"
    "M12 17h.01",
    "globe": "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM2 12h20M12 2a15.3 15.3 0 0 1 4 10 "
    "15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z",
}

# ключ → (источник, запасной эмодзи). Источник: имя файла сайта или "f:<ключ FEATHER>".
SPEC: dict[str, tuple[str, str]] = {
    "deadline": ("clock", "⏰"),
    "digest": ("calendar", "📅"),
    "class": ("bell", "🔔"),
    "mute": ("bell-off", "🔕"),
    "quiet": ("f:moon", "🌙"),
    "morning": ("f:sun", "☀️"),
    "done": ("f:check", "✅"),
    "settings": ("settings", "⚙️"),
    "group": ("group", "👥"),
    "headman": ("crown", "👑"),
    "teacher": ("f:user", "👤"),
    "room": ("geo", "📍"),
    "subject": ("document", "📚"),
    "files": ("files", "🗂"),
    "web": ("f:globe", "🌐"),
    "edit": ("edit", "✏️"),
    "delete": ("delete", "🗑"),
    "warn": ("f:alert", "⚠️"),
    "link": ("f:link", "🔗"),
    "queue": ("f:clipboard", "📋"),
    "refresh": ("f:refresh", "🔄"),
    "close": ("f:x", "❌"),
    "add": ("f:plus", "➕"),
    "next": ("f:arrow", "➡️"),
    "urgent": ("f:flame", "🔥"),
    "leave": ("f:logout", "🚪"),
    "home": ("home", "🏠"),
    "time": ("clock", "🕐"),
    "online": ("f:video", "💻"),
    "back": ("f:back", "◀️"),
    "help": ("f:help", "❓"),
}


def svg_for(source: str) -> str:
    if source.startswith("f:"):
        path = FEATHER[source[2:]]
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
            'stroke="#fff" stroke-width="2.3" stroke-linecap="round" stroke-linejoin="round">'
            f'<path d="{path}"/></svg>'
        )
    if source == "bell-off":
        # колокольчик сайта, перечёркнутый с зазором: маска вырезает полосу под линией
        bell = svg_for("bell")
        body = bell[bell.index(">") + 1 : bell.rindex("</svg>")]
        slash = "M2.5 2.5L17.5 17.5"
        return (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 20 20" fill="none">'
            '<mask id="m"><rect width="20" height="20" fill="#fff"/>'
            f'<path d="{slash}" stroke="#000" stroke-width="5" stroke-linecap="round"/></mask>'
            f'<g mask="url(#m)">{body}</g>'
            f'<path d="{slash}" stroke="#fff" stroke-width="2" stroke-linecap="round"/></svg>'
        )
    raw = (ICONS / f"{source}.svg").read_text()
    raw = re.sub(r'stroke="#[0-9A-Fa-f]{3,6}"', 'stroke="#fff"', raw)
    return re.sub(r'fill="#[0-9A-Fa-f]{3,6}"', 'fill="#fff"', raw)


def render() -> list[tuple[str, Path]]:
    OUT.mkdir(parents=True, exist_ok=True)
    pad = (TILE - GLYPH) // 2
    done = []
    for key, (source, _fb) in SPEC.items():
        svg = svg_for(source)
        # глиф GLYPH×GLYPH в центре прозрачной плитки TILE×TILE
        inner = re.sub(
            r"<svg\b", f'<svg x="{pad}" y="{pad}" width="{GLYPH}" height="{GLYPH}"', svg, count=1
        )
        inner = re.sub(r'(<svg[^>]*?)\swidth="20" height="20"', r"\1", inner, count=1)
        tile = (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{TILE}" height="{TILE}">{inner}</svg>'
        )
        src = OUT / f"{key}.svg"
        png = OUT / f"{key}.png"
        src.write_text(tile)
        subprocess.run(
            ["rsvg-convert", "-w", str(TILE), "-h", str(TILE), "-o", png, src], check=True
        )
        # та же иконка крупнее — для картинок-карточек бота
        CARD_ICONS.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["rsvg-convert", "-w", "192", "-h", "192", "-o", CARD_ICONS / f"{key}.png", src],
            check=True,
        )
        done.append((key, png))
    return done


async def upload() -> None:
    from aiogram import Bot
    from aiogram.types import FSInputFile, InputSticker

    owner = int(os.environ["EMOJI_OWNER_ID"])
    bot = Bot(os.environ["TELEGRAM_BOT_TOKEN"])
    me = await bot.get_me()
    name = f"{SET_PREFIX}_by_{me.username}"
    tiles = render()

    try:
        stale = [s.file_id for s in (await bot.get_sticker_set(name)).stickers]
    except Exception:
        stale = []

    ids: dict[str, str] = {}
    for n, (key, png) in enumerate(tiles):
        sticker = InputSticker(sticker=FSInputFile(png), format="static", emoji_list=[SPEC[key][1]])
        if not stale and n == 0:
            await bot.create_new_sticker_set(
                user_id=owner,
                name=name,
                title=SET_TITLE,
                stickers=[sticker],
                sticker_type="custom_emoji",
                needs_repainting=True,
            )
        else:
            await bot.add_sticker_to_set(user_id=owner, name=name, sticker=sticker)
        # порядок в наборе после пакетной загрузки не гарантирован — читаем id сразу
        ids[key] = (await bot.get_sticker_set(name)).stickers[-1].custom_emoji_id or ""
        await asyncio.sleep(0.3)

    for file_id in stale:
        await bot.delete_sticker_from_set(sticker=file_id)

    IDS_FILE.write_text(
        json.dumps(
            {"set": name, "ids": ids, "fallback": {k: fb for k, (_s, fb) in SPEC.items()}},
            ensure_ascii=False,
            indent=1,
        )
        + "\n"
    )
    print(f"{name}: {len(ids)} эмодзи → {IDS_FILE.relative_to(ROOT)}")
    await bot.session.close()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "render"
    if cmd == "render":
        for key, png in render():
            print(key, png.relative_to(ROOT))
    elif cmd == "upload":
        asyncio.run(upload())
    else:
        sys.exit(__doc__)
