"""Подгруппы в названиях предметов (#170).

В расписании rasp у одного предмета бывают варианты по подгруппам:
«Разработка мобильных приложений 1 п/г», «… 2 п/г». В «Предметах» это один
предмет: варианты привязываются к базовому (subjects.parent_id), а в расписании
остаются как есть — студенту важно видеть свою подгруппу.
"""

import re

_MARK = r"(?:п\s*/\s*г|п\.?\s*г|подгр(?:уппа|\.)?)"
SUBGROUP_RE = re.compile(
    rf"""\s*[(\[,]?\s*
        (?:
            (?P<n1>\d)\s*(?:-?\s*я\s*)?{_MARK}\.?   # «1 п/г», «1-я подгруппа», «(2 пг)»
          | {_MARK}\.?\s*(?P<n2>\d)              # «п/г 1», «подгр. 2»
        )
        \s*[)\]]?\s*$""",
    re.IGNORECASE | re.VERBOSE,
)


def split_subgroup(name: str) -> tuple[str, int | None]:
    """«Разработка мобильных приложений 1 п/г» → («Разработка мобильных приложений», 1)."""
    m = SUBGROUP_RE.search(name)
    if not m:
        return name, None
    base = name[: m.start()].rstrip(" -–—,")
    if not base:
        return name, None
    return base, int(m.group("n1") or m.group("n2"))
