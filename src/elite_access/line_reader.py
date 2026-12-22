"""Step through a long menu text one line at a time without moving the game's focus."""
from __future__ import annotations

import re

from .i18n import pick

_BREAK_RE = re.compile(r'[.!?…]["\'”’)\]]*\s+|\s*\n\s*')
# A full stop after one of these, or after a single initial, does not end a sentence.
# 'No.' is left out because it is a common answer in the facts.
_ABBREVIATIONS = frozenset({'dr', 'mr', 'mrs', 'ms', 'st', 'vs', 'est', 'approx', 'e.g', 'i.e'})


def split_lines(text: str | None) -> tuple[str, ...]:
    """Split text into facts and sentences."""
    if not isinstance(text, str):
        return ()
    lines: list[str] = []
    start = 0
    for match in _BREAK_RE.finditer(text):
        if match.group().startswith('.'):
            words = text[start:match.start()].split()
            word = words[-1].lstrip('("\'') if words else ''
            # A lone letter right after a label is a value, such as "Star Class: K."
            initial = len(word) == 1 and word.isalpha() and word.isupper() and len(words) > 1
            if word.casefold() in _ABBREVIATIONS or (initial and not words[-2].endswith(':')):
                continue
        lines.append(text[start:match.end()].strip())
        start = match.end()
    lines.append(text[start:].strip())
    return tuple(line for line in lines if line)


class LineReader:
    """Hold the player's place in one text. A different text starts from the top."""

    def __init__(self) -> None:
        self._text: str | None = None
        self._lines: tuple[str, ...] = ()
        self._index = -1

    def set_text(self, text: str | None) -> bool:
        """Follow the text now on screen and return whether there is anything to read."""
        if text != self._text:
            self._text = text
            self._lines = split_lines(text)
            self._index = -1
        return bool(self._lines)

    def move(self, step: int) -> str | None:
        """Return the next or previous line, or a notice at either end. None when there is no text."""
        if not self._lines:
            return None
        target = self._index + step
        if target < 0:
            return pick('이전 줄이 없습니다', 'No previous line')
        if target >= len(self._lines):
            return pick('다음 줄이 없습니다', 'No more lines')
        self._index = target
        return self._lines[target]
