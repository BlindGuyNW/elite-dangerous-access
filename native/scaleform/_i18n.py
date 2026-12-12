"""Standalone-safe bilingual i18n bridge for native.scaleform modules."""
from __future__ import annotations

import os as _os
from typing import Any

try:
    from elite_access.i18n import (
        format_degrees as _format_degrees,
        format_duration_short as _format_duration_short,
        is_korean as _is_korean,
        ordinal_text as _ordinal_text,
        pick as _pick,
        plural_en as _plural_en,
        position_text as _position_text,
        t as _t,
    )
except Exception:  # pragma: no cover - standalone fallback when src/ is not on sys.path
    def _is_korean(lang: str | None = None) -> bool:
        val = (lang or _os.environ.get('ELITE_ACCESS_LANG') or 'ko').strip().casefold()
        return not val.startswith('en')

    def _pick(ko: str, en: str, *, lang: str | None = None) -> str:
        return ko if _is_korean(lang) else en

    def _t(ko: str, en: str, /, *args: Any, lang: str | None = None, **kwargs: Any) -> str:
        tpl = ko if _is_korean(lang) else en
        return tpl.format(*args, **kwargs) if (args or kwargs) else tpl

    def _plural_en(count: int, singular: str, plural: str | None = None) -> str:
        noun = singular if abs(count) == 1 else (plural if plural is not None else f'{singular}s')
        return f'{count} {noun}'

    def _ordinal_text(index_1based: int, *, lang: str | None = None) -> str:
        return f'{index_1based}번째' if _is_korean(lang) else f'item {index_1based}'

    def _position_text(index_1based: int, total: int, *, lang: str | None = None) -> str:
        return f'{total}개 중 {index_1based}' if _is_korean(lang) else f'{index_1based} of {total}'

    def _format_degrees(deg: int | float, *, lang: str | None = None) -> str:
        if _is_korean(lang):
            return f'{deg}도'
        return f'{deg} degree' if deg == 1 else f'{deg} degrees'

    def _format_duration_short(seconds: float, *, lang: str | None = None) -> str:
        sec = max(0, int(round(seconds)))
        if sec < 60:
            return f'{sec}초' if _is_korean(lang) else _plural_en(sec, 'second')
        mins, rem = divmod(sec, 60)
        if mins < 60:
            if rem == 0:
                return f'{mins}분' if _is_korean(lang) else _plural_en(mins, 'minute')
            return f'{mins}분 {rem}초' if _is_korean(lang) else f'{_plural_en(mins, "minute")} {_plural_en(rem, "second")}'
        hrs, rem_m = divmod(mins, 60)
        if rem_m == 0:
            return f'{hrs}시간' if _is_korean(lang) else _plural_en(hrs, 'hour')
        return f'{hrs}시간 {rem_m}분' if _is_korean(lang) else f'{_plural_en(hrs, "hour")} {_plural_en(rem_m, "minute")}'
