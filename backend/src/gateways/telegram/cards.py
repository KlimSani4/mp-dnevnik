"""Картинки бота: обложки разделов и карточка дня (расписание + дедлайны).

Стиль — как у сайта: графитовый фон, тёплый градиент логотипа, Inter Display.
Рисуем в 2× и уменьшаем: у Pillow нет сглаживания у фигур.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from datetime import time
from functools import cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ASSETS = Path(__file__).with_name("assets")
S = 2  # суперсэмплинг
W = 1280

BG = (17, 17, 19)
SURFACE = (28, 28, 31)
LINE = (44, 44, 48)
TEXT = (250, 250, 250)
MUTED = (161, 161, 170)
DIM = (113, 113, 122)
ORANGE = (238, 117, 27)
AMBER = (251, 191, 60)
CORAL = (242, 139, 110)


@cache
def _font(weight: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(ASSETS / "fonts" / f"InterDisplay-{weight}.ttf"), size * S)


@cache
def _icon(key: str, size: int, color: tuple[int, int, int]) -> Image.Image:
    src = Image.open(ASSETS / "icons" / f"{key}.png").convert("RGBA")
    src = src.resize((size * S, size * S), Image.Resampling.LANCZOS)
    tinted = Image.new("RGBA", src.size, (*color, 255))
    tinted.putalpha(src.getchannel("A"))
    return tinted


def _canvas(h: int) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W * S, h * S), BG)
    _glow(img)
    return img, ImageDraw.Draw(img)


def _glow(img: Image.Image) -> None:
    """Тёплое пятно в правом верхнем углу — цвета логотипа, приглушённые."""
    w, _ = img.size
    layer = Image.new("RGB", img.size, (0, 0, 0))
    d = ImageDraw.Draw(layer)
    r = 340 * S
    d.ellipse((w - r * 1.2, -r * 1.1, w + r * 0.6, r * 0.7), fill=(140, 58, 6))
    d.ellipse((w - r * 0.9, -r * 0.9, w + r * 0.2, r * 0.35), fill=(165, 100, 18))
    layer = layer.filter(ImageFilter.GaussianBlur(150 * S))
    img.paste(ImageChops.add(img, layer), (0, 0))


def _gradient_tile(size: int) -> Image.Image:
    """Скруглённая плитка с градиентом логотипа (жёлтый → оранжевый → коралл)."""
    px = size * S
    grad = Image.new("RGB", (px, px))
    gd = ImageDraw.Draw(grad)
    for y in range(px):
        t = y / max(px - 1, 1)
        if t < 0.55:
            k = t / 0.55
            c = tuple(int(AMBER[i] + (ORANGE[i] - AMBER[i]) * k) for i in range(3))
        else:
            k = (t - 0.55) / 0.45
            c = tuple(int(ORANGE[i] + (CORAL[i] - ORANGE[i]) * k) for i in range(3))
        gd.line((0, y, px, y), fill=c)
    mask = Image.new("L", (px, px), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, px - 1, px - 1), radius=px // 4, fill=255)
    tile = Image.new("RGBA", (px, px), (0, 0, 0, 0))
    tile.paste(grad, (0, 0), mask)
    return tile


def _finish(img: Image.Image) -> bytes:
    out = img.resize((img.width // S, img.height // S), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _text(
    d: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int],
) -> None:
    d.text((xy[0] * S, xy[1] * S), text, font=font, fill=fill)


def _width(text: str, font: ImageFont.FreeTypeFont) -> float:
    return font.getlength(text) / S


def _wrap(text: str, font: ImageFont.FreeTypeFont, width: float, lines: int) -> list[str]:
    words, out, cur = text.split(), [], ""
    for word in words:
        probe = f"{cur} {word}".strip()
        if _width(probe, font) <= width:
            cur = probe
            continue
        if cur:
            out.append(cur)
        cur = word
        if len(out) == lines:
            break
    if cur and len(out) < lines:
        out.append(cur)
    if len(out) == lines and " ".join(out) != " ".join(words):
        last = out[-1]
        while last and _width(last + "…", font) > width:
            last = last[:-1]
        out[-1] = last.rstrip() + "…"
    return out


def _brand(img: Image.Image, d: ImageDraw.ImageDraw, x: float, y: float) -> None:
    logo = Image.open(ASSETS / "logo.png").convert("RGBA")
    h = 40 * S
    logo = logo.resize((int(logo.width * h / logo.height), h), Image.Resampling.LANCZOS)
    img.paste(logo, (int(x * S), int(y * S)), logo)
    _text(d, (x + logo.width / S + 12, y + 4), "Nexora", _font("SemiBold", 26), MUTED)


# ─── Обложки разделов ───


@dataclass(frozen=True)
class Cover:
    title: str
    subtitle: str
    icon: str


COVERS: dict[str, Cover] = {
    "home": Cover("Расписание, задания\nи дедлайны группы", "Московский Политех", "digest"),
    "notify": Cover("Уведомления", "Только то, что требует действия", "class"),
    "settings": Cover("Настройки", "Группа и аккаунт", "settings"),
    "guide": Cover("Как это работает", "Коротко по темам", "help"),
    "group": Cover("Ваша группа", "Номер как в расписании Политеха", "group"),
    "deadlines": Cover("Дедлайны", "Что скоро сдавать", "deadline"),
}


@cache
def cover(key: str) -> bytes:
    c = COVERS[key]
    h = 520
    img, d = _canvas(h)
    _brand(img, d, 64, 56)

    tile = _gradient_tile(208)
    tx, ty = W - 64 - 208, (h - 208) // 2 + 20
    img.paste(tile, (tx * S, ty * S), tile)
    icon = _icon(c.icon, 112, (255, 255, 255))
    img.paste(icon, ((tx + 48) * S, (ty + 48) * S), icon)

    title_font = _font("Bold", 76)
    lines = c.title.split("\n")
    line_h = 88
    sub_y = h - 64 - 40
    top = sub_y - 36 - line_h * len(lines)
    for i, line in enumerate(lines):
        _text(d, (64, top + i * line_h), line, title_font, TEXT)
    _text(d, (66, sub_y), c.subtitle, _font("Medium", 32), MUTED)
    return _finish(img)


# ─── Карточка дня ───


@dataclass(frozen=True)
class CardLesson:
    start: time
    end: time | None
    subject: str
    kind: str | None = None
    place: str | None = None
    teacher: str | None = None
    online: bool = False


@dataclass(frozen=True)
class CardDeadline:
    when: str  # «сегодня до 18:00», «завтра», «02.12»
    title: str
    subject: str
    hot: bool = False  # сегодня или просрочено — выделить


PAD = 56
ROW_GAP = 16


def _lesson_height(lesson: CardLesson, width: float) -> tuple[int, list[str]]:
    lines = _wrap(lesson.subject, _font("SemiBold", 34), width, 2)
    meta = 1 if (lesson.kind or lesson.place or lesson.teacher or lesson.online) else 0
    return 36 + 44 * len(lines) + 40 * meta + 24, lines


def day_card(
    weekday: str,
    date_label: str,
    group: str,
    lessons: list[CardLesson],
    deadlines: list[CardDeadline] | None = None,
    *,
    eyebrow: str | None = None,
) -> bytes:
    """weekday — «Понедельник», date_label — «30 ноября», eyebrow — «Завтра» над заголовком."""
    deadlines = deadlines or []
    body_x = PAD + 168  # колонка времени слева
    body_w = W - body_x - PAD - 32
    rows = [_lesson_height(lesson, body_w) for lesson in lessons]

    header_h = 196 if eyebrow else 168
    lessons_h = sum(r[0] for r in rows) + ROW_GAP * max(len(rows) - 1, 0) if lessons else 180
    dl_h = (68 + 76 * min(len(deadlines), 5)) if deadlines else 0
    h = header_h + lessons_h + (40 + dl_h if dl_h else 0) + 112
    img, d = _canvas(h)

    y = 56
    if eyebrow:
        _text(d, (PAD, y), eyebrow.upper(), _font("SemiBold", 24), ORANGE)
        y += 36
    _text(d, (PAD, y), weekday, _font("Bold", 64), TEXT)
    wd = _width(weekday, _font("Bold", 64))
    _text(d, (PAD + wd + 20, y + 26), date_label, _font("Medium", 32), MUTED)

    # группа — пилюля справа
    gf = _font("SemiBold", 26)
    gw = _width(group, gf) + 40
    gx = W - PAD - gw
    d.rounded_rectangle(
        (gx * S, (y + 14) * S, (W - PAD) * S, (y + 62) * S),
        radius=24 * S,
        fill=SURFACE,
        outline=LINE,
        width=2 * S,
    )
    _text(d, (gx + 20, y + 23), group, gf, MUTED)

    y = header_h
    if not lessons:
        d.rounded_rectangle(
            (PAD * S, y * S, (W - PAD) * S, (y + 160) * S), radius=28 * S, fill=SURFACE
        )
        moon = _icon("quiet", 56, AMBER)
        img.paste(moon, ((PAD + 40) * S, (y + 52) * S), moon)
        _text(d, (PAD + 120, y + 46), "Пар нет", _font("Bold", 44), TEXT)
        _text(d, (PAD + 122, y + 100), "Свободный день", _font("Medium", 28), MUTED)
        y += 180
    else:
        for i, (lesson, (rh, lines)) in enumerate(zip(lessons, rows, strict=True)):
            first = i == 0
            # время
            _text(d, (PAD, y + 30), lesson.start.strftime("%H:%M"), _font("Bold", 36), TEXT)
            if lesson.end:
                _text(d, (PAD, y + 74), lesson.end.strftime("%H:%M"), _font("Medium", 28), DIM)
            # таймлайн: точка и линия
            cx = PAD + 136
            if i < len(lessons) - 1:
                d.line(
                    (cx * S, (y + 52) * S, cx * S, (y + rh + ROW_GAP + 40) * S),
                    fill=LINE,
                    width=3 * S,
                )
            dot = ORANGE if first else (90, 90, 98)
            d.ellipse(((cx - 9) * S, (y + 40) * S, (cx + 9) * S, (y + 58) * S), fill=dot)
            # карточка пары
            d.rounded_rectangle(
                (body_x * S, y * S, (W - PAD) * S, (y + rh) * S), radius=24 * S, fill=SURFACE
            )
            ty = y + 22
            for line in lines:
                _text(d, (body_x + 28, ty), line, _font("SemiBold", 34), TEXT)
                ty += 44
            meta: list[tuple[str | None, str]] = []
            if lesson.kind:
                meta.append((None, lesson.kind.lower()))
            if lesson.online:
                meta.append(("online", "онлайн"))
            elif lesson.place:
                meta.append(("room", lesson.place))
            if lesson.teacher:
                meta.append(("teacher", _short_name(lesson.teacher)))
            mx = body_x + 28
            mf = _font("Medium", 26)
            for j, (icon, label) in enumerate(meta):
                if j:
                    _text(d, (mx, ty + 8), "·", mf, DIM)
                    mx += 22
                if icon:
                    ic = _icon(icon, 26, MUTED)
                    img.paste(ic, (int(mx * S), int((ty + 11) * S)), ic)
                    mx += 34
                if mx + _width(label, mf) > W - PAD - 24:
                    break
                _text(d, (mx, ty + 8), label, mf, MUTED)
                mx += _width(label, mf) + 14
            y += rh + ROW_GAP
        y += 24

    if deadlines:
        y += 16
        clock = _icon("deadline", 34, ORANGE)
        img.paste(clock, (PAD * S, (y + 4) * S), clock)
        _text(d, (PAD + 48, y), "Дедлайны", _font("Bold", 36), TEXT)
        y += 68
        for dl in deadlines[:5]:
            pf = _font("SemiBold", 24)
            pw = _width(dl.when, pf) + 32
            fill = (70, 36, 12) if dl.hot else SURFACE
            color = AMBER if dl.hot else MUTED
            d.rounded_rectangle(
                (PAD * S, (y + 6) * S, (PAD + pw) * S, (y + 50) * S), radius=22 * S, fill=fill
            )
            _text(d, (PAD + 16, y + 14), dl.when, pf, color)
            tx = PAD + pw + 20
            tf = _font("SemiBold", 30)
            title = _wrap(dl.title, tf, W - PAD - tx - 220, 1)[0]
            _text(d, (tx, y + 10), title, tf, TEXT)
            sx = tx + _width(title, tf) + 14
            subj = _wrap(dl.subject, _font("Medium", 26), W - PAD - sx, 1)
            if subj and _width(subj[0], _font("Medium", 26)) > 40:
                _text(d, (sx, y + 14), subj[0], _font("Medium", 26), DIM)
            y += 76

    _brand(img, d, PAD, h - 80)
    return _finish(img)


def _short_name(full: str) -> str:
    """«Иванов Иван Иванович» → «Иванов И. И.»"""
    parts = full.split()
    if len(parts) < 2 or any(p.endswith(".") for p in parts[1:]):
        return full
    return parts[0] + " " + " ".join(p[0] + "." for p in parts[1:3])
