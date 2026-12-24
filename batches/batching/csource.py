from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from batching.headers import blanked, statements

DEFINITION = re.compile(r"\s*(?P<static>static\b)?[\w\s*]*?\b(?P<name>[A-Za-z_]\w*)\s*\([^;{}]*\)\s*\{")
PARAMETER = re.compile(r"\s*(?:const\s+)?(?P<type>\w+)\s+\w+\s*")
CONSTANT = re.compile(r"(?P<sign>case|\.\.\.|==|!=|>=|<=|(?<!<)<(?!<)|(?<![->])>(?!>))\s*(?P<number>0x[0-9a-fA-F]+|\d+)\b(?=\s*(?P<next>\.\.\.)?)")


@dataclass(frozen=True)
class Edit:
    path: Path
    start: int
    old: str
    new: str


@dataclass(frozen=True)
class Body:
    path: Path
    name: str
    start: int
    end: int
    is_static: bool


@dataclass(frozen=True)
class Constant:
    path: Path
    start: int
    sign: str
    text: str

    @property
    def value(self) -> int:
        return int(self.text, 0)


def bodies_of(path: Path, text: str) -> Iterator[Body]:
    clean = blanked(text)
    for start, end in statements(path, text):
        found = DEFINITION.match(clean, start, end)
        if found is not None:
            begin = start + len(found[0]) - len(found[0].lstrip())
            yield Body(path, found["name"], begin, end, found["static"] is not None)


def with_helpers(name: str, bodies: list[Body], text: str) -> list[Body]:
    known = {body.name: body for body in bodies}
    todo, found = [name], dict[str, Body]()
    while todo:
        body = known[todo.pop()]
        if body.name in found:
            continue
        found[body.name] = body
        words = set(re.findall(r"\w+", blanked(text)[body.start : body.end]))
        todo += [each for each in sorted(words & known.keys()) if known[each].is_static]
    return sorted(found.values(), key=lambda body: body.start)


def constants_in(body: Body, text: str) -> Iterator[Constant]:
    for found in CONSTANT.finditer(blanked(text), body.start, body.end):
        if found["next"] is None:
            yield Constant(body.path, found.start("number"), found["sign"], found["number"])


def parameter_types(text: str, start: int, end: int) -> list[tuple[int, str] | None]:
    opened = text.index("(", start, end)
    depth, first, found = 0, opened + 1, list[tuple[int, str] | None]()
    for place in range(opened, end):
        sign = text[place]
        depth += (sign == "(") - (sign == ")")
        if depth == 0 or depth == 1 and sign == ",":
            read = PARAMETER.fullmatch(text, first, place)
            found.append((read.start("type"), read["type"]) if read is not None else None)
            first = place + 1
        if depth == 0:
            break
    return found


def result_type(text: str, start: int, end: int, name: str) -> tuple[int, str] | None:
    found = re.compile(rf"\s*(?:extern\s+)?(?P<type>\w+)\s+{name}\s*\(").match(text, start, end)
    return (found.start("type"), found["type"]) if found is not None else None


def edited(texts: dict[Path, str], edits: tuple[Edit, ...]) -> dict[Path, str]:
    changed = dict(texts)
    for edit in sorted(edits, key=lambda each: each.start, reverse=True):
        text = changed[edit.path]
        if text[edit.start : edit.start + len(edit.old)] != edit.old:
            raise ValueError(f"{edit.path} does not hold {edit.old!r} where the fault is planted")
        changed[edit.path] = text[: edit.start] + edit.new + text[edit.start + len(edit.old) :]
    return changed
