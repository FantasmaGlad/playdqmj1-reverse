from __future__ import annotations

import struct
from dataclasses import dataclass
from functools import cached_property

from bench.errors import Refused

HEADER = struct.Struct("<16sHHIIIIIHHHHHH")
SECTION = struct.Struct("<10I")
SYMBOL = struct.Struct("<IIIBBH")
RELOCATION = struct.Struct("<II")
RELOCATABLE, ARM = 1, 40
PROGBITS, SYMTAB, RELA, NOBITS, REL = 1, 2, 4, 8, 9
UNDEFINED, RESERVED = 0, 0xFF00
OBJECT, FUNCTION = 1, 2


@dataclass(frozen=True)
class Relocation:
    offset: int
    kind: int
    symbol: int


@dataclass(frozen=True)
class Section:
    name: str
    kind: int
    flags: int
    size: int
    align: int
    content: bytes
    relocations: tuple[Relocation, ...]


@dataclass(frozen=True)
class ElfSymbol:
    name: str
    value: int
    size: int
    kind: int
    is_local: bool
    section: int


@dataclass(frozen=True)
class Elf:
    path: str
    sections: tuple[Section, ...]
    symbols: tuple[ElfSymbol, ...]

    def section(self, name: str) -> Section | None:
        return next((section for section in self.sections if section.name == name), None)

    @cached_property
    def functions(self) -> dict[str, ElfSymbol]:
        return {
            symbol.name: symbol
            for symbol in self.symbols
            if symbol.kind == FUNCTION and not symbol.is_local and symbol.section != UNDEFINED
        }


class _Reader:
    def __init__(self, path: str, content: bytes) -> None:
        self.path, self.content = path, content
        header = HEADER.unpack(self.part(0, HEADER.size))
        if header[0][:6] != b"\x7fELF\x01\x01" or header[1:3] != (RELOCATABLE, ARM):
            raise self.fail("wrong header")
        table, width, count, names = header[6], header[11], header[12], header[13]
        if width != SECTION.size or names >= count:
            raise self.fail("wrong section table")
        self.headers = self.records(SECTION, self.part(table, width * count))
        self.contents = [b"" if row[1] in (NOBITS, 0) else self.part(row[4], row[5]) for row in self.headers]
        self.names = self.contents[names]

    def fail(self, cause: str) -> Refused:
        return Refused(self.path, 0, f"not an object for the ARM9: {cause}")

    def part(self, offset: int, size: int) -> bytes:
        if offset + size > len(self.content):
            raise self.fail("cut short")
        return self.content[offset : offset + size]

    def records(self, layout: struct.Struct, content: bytes) -> list[tuple]:
        if len(content) % layout.size:
            raise self.fail("a table of the wrong size")
        return list(layout.iter_unpack(content))

    def name(self, table: bytes, offset: int) -> str:
        end = table.find(b"\0", offset)
        if end < 0:
            raise self.fail("a name without an end")
        return table[offset:end].decode("ascii", "backslashreplace")

    def symbols(self) -> tuple[ElfSymbol, ...]:
        tables = [rank for rank, row in enumerate(self.headers) if row[1] == SYMTAB]
        if len(tables) != 1 or any(row[1] == RELA for row in self.headers):
            raise self.fail("one symbol table and no other form of relocation expected")
        names = self.headers[tables[0]][6]
        if names >= len(self.headers):
            raise self.fail("no table of names")
        found = []
        for name, value, size, info, _, section in self.records(SYMBOL, self.contents[tables[0]]):
            if len(self.headers) <= section < RESERVED:
                raise self.fail("a symbol outside the sections")
            text = self.name(self.contents[names], name)
            found.append(ElfSymbol(text, value, size, info & 15, info >> 4 == 0, section))
        return tuple(found)

    def relocations(self, symbols: int) -> dict[int, tuple[Relocation, ...]]:
        found: dict[int, tuple[Relocation, ...]] = {}
        for rank, row in enumerate(self.headers):
            if row[1] != REL:
                continue
            target = row[7]
            if target >= len(self.headers) or target in found:
                raise self.fail("relocations of no section, or given twice")
            rows = [Relocation(at, info & 0xFF, info >> 8) for at, info in self.records(RELOCATION, self.contents[rank])]
            if any(each.symbol >= symbols or each.offset + 4 > self.headers[target][5] for each in rows):
                raise self.fail("a relocation outside its section")
            found[target] = tuple(sorted(rows, key=lambda each: (each.offset, each.kind, each.symbol)))
        return found


def read_elf(path: str, content: bytes) -> Elf:
    reader = _Reader(path, content)
    symbols = reader.symbols()
    relocations = reader.relocations(len(symbols))
    sections = tuple(
        Section(reader.name(reader.names, row[0]), row[1], row[2], row[5], row[8], reader.contents[rank], relocations.get(rank, ()))
        for rank, row in enumerate(reader.headers)
    )
    return Elf(path, sections, symbols)
