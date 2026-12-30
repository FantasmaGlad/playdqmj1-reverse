from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass

from batching.csource import Edit, result_type
from batching.files import read_text
from batching.headers import blanked
from batching.tree import Tree

BITS = {"u8": 8, "s8": 8, "u16": 16, "s16": 16, "u32": 32, "s32": 32, "int": 32}
RECORD = re.compile(r"^struct (?P<record>\w+) \{(?P<body>.*?)^\}", re.MULTILINE | re.DOTALL)
MEMBER = re.compile(r"\b(?P<type>\w+)\s+(?P<member>\w+)(?:\[\w+\])*(?:\s*:\s*(?P<bits>\d+))?;")
RETURNED = re.compile(r"\breturn\b([^;]*);")
READ, CALLED = re.compile(r"(?:\.|->)\s*(\w+)"), re.compile(r"(\w+)\s*\(")
WORD = re.compile(r"[A-Za-z_]\w*")
LINKS = frozenset(("against", "at", "by", "for", "from", "in", "is", "of", "on", "the", "to", "with"))


@dataclass(frozen=True)
class Member:
    record: str
    name: str
    values: range


def single(word: str) -> str:
    return word.lower().removesuffix("s")


def parts(name: str) -> set[str]:
    return {single(part) for part in name.split("_") if part.isalpha()} - LINKS


def _values(kind: str, bits: str | None = None) -> range | None:
    if kind not in BITS:
        return None
    size = int(bits) if bits else BITS[kind]
    return range(1 << size) if kind[0] == "u" else range(-1 << size - 1, 1 << size - 1)


def _holds(outer: range, inner: range) -> bool:
    return outer.start <= inner.start and inner.stop <= outer.stop


class Tells:
    def __init__(self, tree: Tree) -> None:
        self.tree, self.members = tree, list[Member]()
        for path in sorted((tree.root / "include").rglob("*.h")):
            for record in RECORD.finditer(blanked(read_text(path))):
                for read in MEMBER.finditer(record["body"]):
                    values = _values(read["type"], read["bits"])
                    if values is not None:
                        self.members.append(Member(record["record"], read["member"], values))

    def parameters(self, name: str) -> tuple[str, ...]:
        declared = self.tree.declarations.get(name)
        if declared is None or not declared.is_function:
            return ()
        inside = declared.text[declared.text.index("(") + 1 : declared.text.rindex(")")]
        return tuple(WORD.findall(each)[-1] for each in inside.split(",") if len(WORD.findall(each)) > 1)

    def _result(self, name: str) -> range | None:
        declared = self.tree.declarations.get(name)
        found = result_type(declared.text, 0, len(declared.text), name) if declared is not None and declared.is_function else None
        return _values(found[1]) if found is not None else None

    def _told(self, function: str, body: str) -> Iterator[range | None]:
        words, parameters = parts(function), self.parameters(function)
        returned = " ".join(RETURNED.findall(body))
        read = set(READ.findall(returned))
        for member in self.members:
            named = parts(member.name)
            if member.name in read or named and named <= words and words - named <= parts(member.record):
                yield member.values
        for other in self.tree.declarations:
            is_sister = parameters and self.parameters(other) == parameters and words & parts(other)
            if other != function and (is_sister or other in CALLED.findall(returned)):
                yield self._result(other)

    def betray(self, function: str, edit: Edit, body: str) -> bool:
        old, new = _values(edit.old), _values(edit.new)
        if old is None or new is None:
            return False
        return any(told is not None and _holds(old, told) and not _holds(new, told) for told in self._told(function, body))
