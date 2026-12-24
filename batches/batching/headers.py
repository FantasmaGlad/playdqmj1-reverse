from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from batching.errors import Refused
from batching.files import read_text

MOST_HEADERS = 5000
DIRECTIVE = re.compile(r"^[ \t]*#(?:.*\\\n)*.*$", re.MULTILINE)
LITERAL = re.compile(r"'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"")
FUNCTION = re.compile(r"^(?!typedef\b|SIZE_IS\b|FIELD_AT\b)[\w\s*]*?\b(?P<name>[A-Za-z_]\w*)\s*\((?P<parameters>.*)\)$", re.DOTALL)
VARIABLE = re.compile(r"^extern\b[^(]*?(?P<name>[A-Za-z_]\w*)\s*(?:\[[^\]]*\]\s*)*$", re.DOTALL)
POINTER = re.compile(r"^extern\b.*\(\s*\*\s*(?:const\s+)?(?P<name>[A-Za-z_]\w*)\b.*$", re.DOTALL)


@dataclass(frozen=True)
class Declaration:
    name: str
    path: Path
    start: int
    end: int
    text: str
    is_function: bool

    @property
    def shown(self) -> str:
        return " ".join(self.text.split()) + ";"


def blanked(text: str) -> str:
    def hide(found: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", found[0])

    return LITERAL.sub(hide, DIRECTIVE.sub(hide, text))


def statements(path: Path, text: str) -> Iterator[tuple[int, int]]:
    depth, start = 0, 0
    for place, sign in enumerate(blanked(text)):
        if sign == "{":
            depth += 1
        elif sign == "}":
            depth -= 1
            if depth < 0:
                raise Refused(path, text.count("\n", 0, place) + 1, "a brace closes nothing")
        if depth == 0 and sign in ";}":
            end = place + (sign == "}")
            yield start, end
            start = place + 1
    if depth:
        raise Refused(path, text.count("\n") + 1, "a brace is not closed")


def _read(path: Path, relative: Path) -> Iterator[Declaration]:
    text = read_text(path)
    clean = blanked(text)
    for start, end in statements(relative, text):
        row = clean[start:end]
        begin = start + len(row) - len(row.lstrip())
        row = row.strip()
        found = FUNCTION.match(row) or None
        pointer = POINTER.match(row)
        known = pointer or found or VARIABLE.match(row)
        if known is not None and "{" not in row:
            yield Declaration(known["name"], relative, begin, end, text[begin:end], pointer is None and found is not None)


def declarations_of(root: Path) -> dict[str, Declaration]:
    paths = sorted((root / "include").rglob("*.h"))
    if len(paths) > MOST_HEADERS:
        raise Refused(root / "include", 0, f"more than {MOST_HEADERS} headers")
    found: dict[str, Declaration] = {}
    for path in paths:
        for each in _read(path, path.relative_to(root)):
            before = found.setdefault(each.name, each)
            if before is not each and before.shown != each.shown:
                raise Refused(each.path, 0, f"{each.name} is declared otherwise in {before.path}")
    return found
