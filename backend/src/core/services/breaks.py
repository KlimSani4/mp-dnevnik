"""«Только на переменах» (#32): во время пары уведомление ждёт её конца."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, time


def hold_until(
    spans: Iterable[tuple[time, time]], now: datetime, deadline: datetime | None = None
) -> datetime | None:
    """Когда отправить: None — сейчас, иначе конец идущей пары.

    Если срок наступит раньше конца пары, ждать нельзя — шлём сразу.
    """
    t = now.time().replace(tzinfo=None)
    for start, end in spans:
        if start <= t < end:
            until = datetime.combine(now.date(), end, now.tzinfo)
            if deadline is not None and deadline <= until:
                return None
            return until
    return None
