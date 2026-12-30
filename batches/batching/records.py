from __future__ import annotations

import re
from dataclasses import dataclass

from batching.files import read_text
from batching.headers import blanked
from batching.tree import Tree

SIZED = re.compile(r"^SIZE_IS\(struct (?P<record>\w+), (?P<size>\w+)\);$", re.MULTILINE)
PLACED = re.compile(r"^FIELD_AT\(struct (?P<record>\w+), (?P<field>\w+), (?P<offset>\w+)\);$", re.MULTILINE)
RECORD = re.compile(r"^struct (?P<record>\w+) \{(?P<body>.*?)^\}", re.MULTILINE | re.DOTALL)
MEMBER = re.compile(r"\b(?P<field>\w+)(?:\[\w+\])?(?: : \d+)?;")
BYTE = re.compile(r"\bu8 (?P<field>\w+)(?:\[\w+\])?;")
VARIABLE = re.compile(r"extern\s+(?:const\s+)?(?P<struct>struct\s+)?(?P<type>\w+)\s+(?P<pointer>\*\s*)?\w+\s*(?:\[.*\])?")
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Field:
    symbol: str
    step: int
    count: int
    offset: int
    subject: str

    def row(self, most: int) -> str:
        return f"* {self.symbol} {_shown(self.step)} {self.count} {_shown(self.offset)} 1 {most}"


def _shown(number: int) -> str:
    return str(number) if number < 10 else f"{number:#x}"


class Records:
    def __init__(self, tree: Tree) -> None:
        self.tree = tree
        self.sizes: dict[str, int] = {}
        self.fields: dict[tuple[str, int], str] = {}
        self.members: dict[str, set[str]] = {}
        for path in sorted((tree.root / "include").rglob("*.h")):
            text = blanked(read_text(path))
            found = {read["record"]: set(BYTE.findall(read["body"])) for read in RECORD.finditer(text)}
            self.members |= {read["record"]: set(MEMBER.findall(read["body"])) for read in RECORD.finditer(text)}
            self.sizes |= {read["record"]: int(read["size"], 0) for read in SIZED.finditer(text)}
            for read in PLACED.finditer(text):
                if read["field"] in found.get(read["record"], ()):
                    self.fields[read["record"], int(read["offset"], 0)] = read["field"]

    def _type(self, symbol: str) -> re.Match[str] | None:
        declared = self.tree.declarations.get(symbol)
        return VARIABLE.fullmatch(" ".join(declared.text.split())) if declared is not None and not declared.is_function else None

    def size(self, symbol: str) -> int | None:
        read = self._type(symbol)
        return self.sizes.get(read["type"]) if read is not None and read["struct"] else None

    def named_in(self, symbol: str, words: set[str]) -> str | None:
        read = self._type(symbol)
        names = self.members.get(read["type"], set()) if read is not None and read["struct"] else {symbol} if read is not None else set()
        found = [name for name in names if name.removesuffix("s") in words]
        return found[0] if len(found) == 1 else None

    def subject(self, symbol: str, offset: int) -> str | None:
        read = self._type(symbol)
        if read is None:
            return None
        name = self.fields.get((read["type"], offset)) if read["struct"] else symbol if read["type"] == "u8" and offset == 0 else None
        return name.replace("_", " ") if name is not None and UNKNOWN not in name else None

    def field(self, symbol: str, offset: int, steps: list[int], room: int | None) -> Field | None:
        size = self.size(symbol)
        subject = self.subject(symbol, offset)
        if subject is None or steps not in ([], [size]):
            return None
        if size is None:
            return Field(symbol, 1, 1, 0, subject)
        count = 1 if not steps else (room or 0) // size
        return Field(symbol, size, count, offset, subject) if count else None
