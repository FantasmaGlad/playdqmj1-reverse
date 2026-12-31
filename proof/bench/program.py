from __future__ import annotations

import hashlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from functools import cached_property

from bench.dwarf import Dwarf
from bench.elf import FUNCTION, NOBITS, OBJECT, ElfSymbol, Relocation
from bench.errors import Refused
from bench.gamemap import GameMap
from bench.symbols import Symbols
from bench.tree import Built, Tree
from bench.types import Types
from bench.wides import wides_in, words_of_wides
from bench.written import Written

OURS = 0x02600000
LARGEST_PROGRAM = 0x100000
WORD_KINDS, CALL_KINDS, NOTHING = frozenset((2,)), frozenset((1, 28, 29)), frozenset((40,))
JUMP = 29
BRANCH_REACH = 1 << 25
LINKED_THUMB = 0xFA000000
ALWAYS = 0xE
THUMB, DATA = "$t", "$d"
MARKS = ("$a", THUMB, DATA)

type Key = tuple[str, int]


@dataclass(frozen=True)
class Closure:
    fingerprint: str
    sections: tuple[int, ...]
    targets: frozenset[str]
    helpers: frozenset[str]


@dataclass(frozen=True)
class Placed:
    content: bytes
    start: int
    is_thumb: bool
    size: int
    functions: tuple[tuple[int, int], ...]
    code: tuple[tuple[int, int, bool], ...]
    targets: dict[int, str] = field(compare=False)
    labels: tuple[tuple[int, int, str], ...] = ()
    objects: tuple[tuple[int, int, str], ...] = ()
    relocated: frozenset[int] = frozenset()
    units: tuple[Unit, ...] = field(default=(), compare=False)

    @cached_property
    def digest(self) -> str:
        return hashlib.sha256(self.content + self.start.to_bytes(4, "little")).hexdigest()


class Unit:
    def __init__(self, built: Built, symbols: Symbols) -> None:
        self.source, self.elf, self.symbols = built.source, built.elf, symbols
        self._expand = built.expand

    @cached_property
    def types(self) -> Types:
        return Types(Dwarf(self.elf))

    @cached_property
    def written(self) -> Written:
        return Written(self._expand())

    def _asked(self, names: Iterable[str]) -> tuple[frozenset[str], frozenset[str]]:
        own = frozenset(name.split(".")[0] for name in names) & self.written.bodies.keys()
        known = frozenset(name for name, symbol in self.symbols.by_name.items() if symbol.is_function)
        return own | self.types.dwarf.inlined_in(own), known

    def values(self, names: Iterable[str]) -> frozenset[int]:
        asked = self._asked(names)
        return self.written.values(*asked) | words_of_wides(self.written, *asked)

    def wides(self, names: Iterable[str]) -> frozenset[int]:
        return wides_in(self.written, *self._asked(names))

    def fail(self, cause: str) -> Refused:
        return Refused(str(self.source), 0, cause)

    def closure(self, name: str) -> Closure:
        order, digest = [self.elf.functions[name].section], hashlib.sha256()
        targets, helpers = set(), set()
        for rank in order:
            section = self.elf.sections[rank]
            content = hashlib.sha256(b"" if section.kind == NOBITS else section.content).hexdigest()
            digest.update(f"section {section.kind} {section.flags} {section.align} {section.size} {content}\n".encode())
            for relocation in section.relocations:
                symbol = self.elf.symbols[relocation.symbol]
                target = "" if relocation.kind in NOTHING else self._target(symbol, order)
                digest.update(f"{relocation.offset} {relocation.kind} {target}\n".encode())
                if not symbol.is_local and relocation.kind not in NOTHING:
                    targets.add(symbol.name)
        for symbol in self.elf.symbols:
            if symbol.is_local and symbol.kind == FUNCTION and symbol.section in order:
                helpers.add(symbol.name)
        return Closure(digest.hexdigest(), tuple(order), frozenset(targets), frozenset(helpers))

    def _target(self, symbol: ElfSymbol, order: list[int]) -> str:
        if not symbol.is_local:
            known = self.symbols.by_name.get(symbol.name)
            return f"common {symbol.name}" if known is None else f"{known.module} {known.address:#010x}"
        if symbol.section not in range(1, len(self.elf.sections)):
            raise self.fail("a symbol without a section")
        if symbol.section not in order:
            order.append(symbol.section)
        return f"section {order.index(symbol.section)} {symbol.value}"


class Program:
    def __init__(self, tree: Tree, game: GameMap, symbols: Symbols) -> None:
        self.tree, self.game, self.symbols = tree, game, symbols
        self.units: dict[str, Unit] = {}
        self.common: dict[str, Unit] = {}
        for built in tree.built():
            self._add(Unit(built, symbols))

    def _add(self, unit: Unit) -> None:
        for name in unit.elf.functions:
            symbol = self.symbols.by_name.get(name)
            if symbol is not None and not symbol.is_function:
                raise unit.fail(f"{name} is written as a function and is data in the map")
            holder = self.common if symbol is None else self.units
            if name in holder:
                raise unit.fail(f"{name} is also in {holder[name].source}")
            holder[name] = unit

    def functions(self, module: str | None = None) -> list[str]:
        places = {name: self.symbols.by_name[name].place for name in self.units}
        return sorted((name for name in places if module in (None, places[name][0])), key=lambda name: places[name])

    def unit(self, name: str) -> Unit:
        if name not in self.units:
            raise Refused(self.tree.root, 0, f"{name} is not written in C")
        return self.units[name]

    def place(self, name: str, unit: Unit | None = None) -> Placed:
        return _Linker(self, name, unit or self.unit(name)).link()


class _Linker:
    def __init__(self, program: Program, name: str, unit: Unit) -> None:
        self.program, self.name, self.unit = program, name, unit
        self.content = bytearray()
        self.starts: dict[Key, int] = {}
        self.units: dict[str, Unit] = {}
        self.targets: dict[int, str] = {}
        self.relocated: set[int] = set()

    def link(self) -> Placed:
        main = self.unit.elf.functions[self.name]
        self._add(self.unit, main.section)
        for (source, rank), start in self.starts.items():
            unit = self.units[source]
            for relocation in unit.elf.sections[rank].relocations:
                self._apply(unit, start, relocation)
        start = OURS + self.starts[str(self.unit.source), main.section] + main.value
        functions = tuple(
            (OURS + at, OURS + at + self.units[source].elf.sections[rank].size) for (source, rank), at in self.starts.items()
        )
        labels = tuple(sorted((low, high, name) for low, high, name in self._named(FUNCTION)))
        objects = tuple(sorted(self._named(OBJECT)))
        return Placed(
            bytes(self.content), start & ~1, bool(start & 1), main.size, functions, tuple(self._code()), self.targets, labels, objects,
            frozenset(self.relocated), tuple(self.units.values()),
        )

    def _named(self, kind: int) -> Iterator[tuple[int, int, str]]:
        for (source, rank), at in self.starts.items():
            for each in self.units[source].elf.symbols:
                if each.section == rank and each.kind == kind:
                    low = OURS + at + (each.value & ~1 if kind == FUNCTION else each.value)
                    yield low, low + each.size, each.name

    def _code(self) -> Iterator[tuple[int, int, bool]]:
        for (source, rank), at in self.starts.items():
            elf = self.units[source].elf
            marks = sorted((each.value, each.name[:2]) for each in elf.symbols if each.section == rank and each.name[:2] in MARKS)
            ends = [*(value for value, _ in marks[1:]), elf.sections[rank].size]
            for (start, mark), end in zip(marks, ends, strict=False):
                if mark != DATA and start < end:
                    yield OURS + at + start, OURS + at + end, mark == THUMB

    def _add(self, unit: Unit, rank: int) -> None:
        key = str(unit.source), rank
        if key in self.starts:
            return
        self.units[key[0]] = unit
        section = unit.elf.sections[rank]
        self.content += bytes(-len(self.content) % max(4, section.align))
        self.starts = {**self.starts, key: len(self.content)}
        self.content += section.content.ljust(section.size, b"\0")
        if len(self.content) > LARGEST_PROGRAM:
            raise unit.fail(f"{self.name} is larger than {LARGEST_PROGRAM} bytes")
        self._discover(key)

    def _discover(self, key: Key) -> None:
        unit = self.units[key[0]]
        for relocation in unit.elf.sections[key[1]].relocations:
            if relocation.kind in NOTHING:
                continue
            symbol = unit.elf.symbols[relocation.symbol]
            if symbol.is_local:
                self._add(unit, symbol.section)
            elif symbol.name not in self.program.symbols.by_name:
                holder = self.program.common.get(symbol.name)
                if holder is None:
                    raise unit.fail(f"{symbol.name} is neither in rom/eur nor written in C")
                self._add(holder, holder.elf.functions[symbol.name].section)

    def _aim(self, unit: Unit, symbol: ElfSymbol) -> tuple[int, bool]:
        if symbol.is_local:
            return OURS + self.starts[str(unit.source), symbol.section] + symbol.value, False
        known = self.program.symbols.by_name.get(symbol.name)
        if known is None:
            holder = self.program.common[symbol.name]
            found = holder.elf.functions[symbol.name]
            return OURS + self.starts[str(holder.source), found.section] + found.value, False
        function = self.program.game.function(known.place) if known.is_function else None
        self.targets[known.address] = symbol.name
        return known.address, function is not None and function.is_thumb

    def _apply(self, unit: Unit, start: int, relocation: Relocation) -> None:
        if relocation.kind in NOTHING:
            return
        at = start + relocation.offset
        word = int.from_bytes(self.content[at : at + 4], "little")
        aim, is_thumb = self._aim(unit, unit.elf.symbols[relocation.symbol])
        if relocation.kind in WORD_KINDS:
            word = (word + aim | is_thumb) & 0xFFFFFFFF
            self.relocated.add(OURS + at)
        elif relocation.kind in CALL_KINDS:
            word = self._branch(unit, relocation, word, OURS + at, aim, is_thumb)
        else:
            raise unit.fail(f"{self.name}: relocation {relocation.kind} is not known")
        self.content[at : at + 4] = word.to_bytes(4, "little")

    def _branch(self, unit: Unit, relocation: Relocation, word: int, at: int, aim: int, is_thumb: bool) -> int:
        addend = (word & 0xFFFFFF) - ((word & 0x800000) << 1) << 2
        far = aim + addend - at
        if not -BRANCH_REACH <= far < BRANCH_REACH or far % (2 if is_thumb else 4):
            raise unit.fail(f"{self.name}: a call goes too far")
        if is_thumb:
            if relocation.kind == JUMP or word >> 28 != ALWAYS or word & 0x0F000000 != 0x0B000000:
                raise unit.fail(f"{self.name}: a jump to a Thumb function needs a veneer")
            return LINKED_THUMB | (far & 2) << 23 | far >> 2 & 0xFFFFFF
        return word & 0xFF000000 | far >> 2 & 0xFFFFFF
