from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from bench.elf import Elf
from bench.errors import Refused

VERSION, COMPILE_UNIT, POINTER = 5, 1, 4
NAME, BYTE_SIZE, ENCODING, UPPER_BOUND, COUNT, TYPE = 0x03, 0x0B, 0x3E, 0x2F, 0x37, 0x49
ABSTRACT_ORIGIN, DECLARATION, DECL_LINE = 0x31, 0x3C, 0x3B
KEPT = frozenset((NAME, BYTE_SIZE, ENCODING, UPPER_BOUND, COUNT, TYPE, ABSTRACT_ORIGIN, DECLARATION, DECL_LINE))
IMPLICIT = 0x21
STRING, STRING_OFFSET, LINE_STRING_OFFSET = 0x08, 0x0E, 0x1F
FIXED = {
    0x01: 4, 0x05: 2, 0x06: 4, 0x07: 8, 0x0B: 1, 0x0C: 1, 0x0E: 4, 0x10: 4, 0x11: 1, 0x12: 2, 0x13: 4,
    0x14: 8, 0x17: 4, 0x19: 0, 0x1F: 4, 0x20: 8, 0x25: 1, 0x26: 2, 0x28: 4, 0x29: 1, 0x2A: 2, 0x2C: 4,
}
SIGNED, UNSIGNED = 0x0D, frozenset((0x0F, 0x15, 0x1A, 0x1B, 0x22, 0x23))
BLOCKS = {0x03: 2, 0x04: 4, 0x0A: 1}
LONG_BLOCKS = frozenset((0x09, 0x18))
REFERENCES = frozenset((0x11, 0x12, 0x13, 0x14, 0x15))
SUBPROGRAM, INLINED = 0x2E, 0x1D


@dataclass
class Entry:
    offset: int
    tag: int
    values: dict[int, Any]
    children: list[Entry] = field(default_factory=list)


class _Cursor:
    def __init__(self, content: bytes, at: int, fail: Callable[[str], Refused]) -> None:
        self.content, self.at, self.fail = content, at, fail

    def take(self, size: int) -> bytes:
        found = self.content[self.at : self.at + size]
        if len(found) != size:
            raise self.fail("the types are cut short")
        self.at += size
        return found

    def number(self, size: int) -> int:
        return int.from_bytes(self.take(size), "little")

    def leb(self, signed: bool = False) -> int:
        value = shift = 0
        while True:
            byte = self.number(1)
            value |= (byte & 127) << shift
            shift += 7
            if not byte & 128:
                break
        return value - (1 << shift) if signed and byte & 64 else value

    def string(self) -> str:
        end = self.content.find(b"\0", self.at)
        if end < 0:
            raise self.fail("a name without an end")
        text = self.content[self.at : end].decode("ascii", "backslashreplace")
        self.at = end + 1
        return text


class Dwarf:
    def __init__(self, elf: Elf) -> None:
        self.path = elf.path
        self.info, self.abbreviations, self.strings, self.lines = (
            self._content(elf, name) for name in (".debug_info", ".debug_abbrev", ".debug_str", ".debug_line_str")
        )
        self.entries: dict[int, Entry] = {}
        self.top: list[Entry] = []
        at = 0
        while at < len(self.info):
            at = self._unit(at)
        if not self.top:
            raise self.fail("no types, compile with -gdwarf-5")

    def fail(self, cause: str) -> Refused:
        return Refused(self.path, 0, cause)

    @staticmethod
    def _content(elf: Elf, name: str) -> bytes:
        section = elf.section(name)
        return b"" if section is None else section.content

    def _unit(self, at: int) -> int:
        cursor = _Cursor(self.info, at, self.fail)
        size = cursor.number(4)
        end = cursor.at + size
        version, kind, pointer, table = cursor.number(2), cursor.number(1), cursor.number(1), cursor.number(4)
        if (version, kind, pointer) != (VERSION, COMPILE_UNIT, POINTER) or end > len(self.info):
            raise self.fail("types of an unknown form")
        shapes = self._shapes(table)
        stack: list[list[Entry]] = [self.top]
        while cursor.at < end:
            offset = cursor.at
            code = cursor.leb()
            if code == 0:
                if len(stack) < 2:
                    break
                stack.pop()
                continue
            if code not in shapes:
                raise self.fail(f"abbreviation {code} is missing")
            tag, has_children, attributes = shapes[code]
            entry = Entry(offset, tag, self._values(cursor, attributes, at))
            self.entries[offset] = entry
            stack[-1].append(entry)
            if has_children:
                stack.append(entry.children)
        return end

    def _shapes(self, at: int) -> dict[int, tuple[int, bool, list[tuple[int, int, int]]]]:
        cursor = _Cursor(self.abbreviations, at, self.fail)
        shapes = {}
        while code := cursor.leb():
            tag, has_children = cursor.leb(), bool(cursor.number(1))
            attributes = []
            while True:
                name, form = cursor.leb(), cursor.leb()
                constant = cursor.leb(signed=True) if form == IMPLICIT else 0
                if not name and not form:
                    break
                attributes.append((name, form, constant))
            shapes[code] = (tag, has_children, attributes)
        return shapes

    def _values(self, cursor: _Cursor, attributes: list[tuple[int, int, int]], unit: int) -> dict[int, Any]:
        found = {}
        for name, form, constant in attributes:
            value = constant if form == IMPLICIT else self._value(cursor, form)
            if name in KEPT:
                found[name] = value + unit if form in REFERENCES else value
        return found

    def _value(self, cursor: _Cursor, form: int) -> Any:
        if form in FIXED:
            value = cursor.number(FIXED[form])
            if form == STRING_OFFSET:
                return _Cursor(self.strings, value, self.fail).string()
            if form == LINE_STRING_OFFSET:
                return _Cursor(self.lines, value, self.fail).string()
            return value
        if form == STRING:
            return cursor.string()
        if form == SIGNED or form in UNSIGNED:
            return cursor.leb(signed=form == SIGNED)
        if form in BLOCKS:
            return cursor.take(cursor.number(BLOCKS[form]))
        if form in LONG_BLOCKS:
            return cursor.take(cursor.leb())
        raise self.fail(f"form {form:#x} of the types is not known")

    def named(self, tag: int) -> Iterator[tuple[str, Entry]]:
        for unit in self.top:
            for entry in unit.children:
                if entry.tag == tag:
                    origin = self.entries.get(entry.values.get(ABSTRACT_ORIGIN, -1), entry)
                    if NAME in origin.values:
                        yield origin.values[NAME], origin

    def inlined_in(self, functions: Iterable[str]) -> frozenset[str]:
        wanted, found = frozenset(functions), set()
        todo = [each for unit in self.top for each in unit.children if each.tag == SUBPROGRAM and self._name(each) in wanted]
        while todo:
            entry = todo.pop()
            if entry.tag == INLINED:
                found.add(self._name(entry))
            todo += entry.children
        return frozenset(found)

    def _name(self, entry: Entry) -> str:
        while NAME not in entry.values and entry.values.get(ABSTRACT_ORIGIN) in self.entries:
            entry = self.entries[entry.values[ABSTRACT_ORIGIN]]
        return entry.values.get(NAME, "")
