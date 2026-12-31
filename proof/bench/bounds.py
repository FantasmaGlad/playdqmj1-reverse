from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from bench.errors import Refused
from bench.gamemap import GameMap
from bench.layout import Layout, lay_out
from bench.symbols import FOLDER, Symbols, rows_of
from bench.types import Kind, Prototype

NUMBER = r"-?(?:0x[0-9a-f]+|\d+)"
SEPARATOR = " : "
REASON = re.compile(r"[\x20-\x7e]{1,300}")
LARGEST_BUFFER = 0x3000
EXPECTED = {
    "ranges.txt": "result <function> <min> <max>, parameter <name> <min> <max> or buffer <function> <rank> <bytes>",
    "domains.txt": "<function or *> <base or @pointer> <step> <count> <offset> <length> <maximum> [mask]",
    "infeasible.txt": "<function> 0x<address> <taken, passed, equal, bit-rank, above-rank, last-rank or row-rank>",
    "justified.txt": "result <function>, strict <function> <cell> <call>, access <function> 0x<address>, mutant <function> <16 digits> or ours <function> <16 digits> <place> <outcome>",
}
FORMS = {
    "ranges.txt": (
        rf"(?:result|parameter) \w+ {NUMBER} {NUMBER}",
        r"buffer \w+ \d+ [1-9]\d*",
    ),
    "domains.txt": (rf"(?:\w+|\*) @?\w+(?: {NUMBER}){{5,6}}",),
    "infeasible.txt": (r"\w+ 0x[0-9a-f]{8} (?:taken|passed|equal|bit-[12]?\d|bit-3[01]|above-\d{1,2}|last-\d{1,2}|row-\d{1,5})",),
    "justified.txt": (
        r"result \w+",
        r"strict \w+ \S+ 0x[0-9a-f]{8}",
        r"access \w+ 0x[0-9a-f]{8}",
        r"mutant \w+ [0-9a-f]{16}",
        r"ours \w+ [0-9a-f]{16} [\w.]+\+0x[0-9a-f]+ (?:[a-z-]+|(?:entry|byte|bit|mask|same|above|last|row)-\d{1,6}(?:[,-]\d{1,6})*)(?::[\w.]+\+0x[0-9a-f]+)?",
    ),
}


@dataclass(frozen=True)
class Domain:
    row: str
    function: str
    base: int
    is_pointer: bool
    step: int
    count: int
    offset: int
    length: int
    top: int
    mask: int

    @property
    def highest(self) -> int:
        return ~self.mask & 255 | self.top

    def clip(self, value: int) -> int:
        return value if value & self.mask <= self.top else value & ~self.mask & 255 | self.top

    def holds(self, address: int, base: int) -> bool:
        past = address - base & 0xFFFFFFFF
        return 0 <= past < self.step * self.count and self.offset <= past % self.step < self.offset + self.length


class Bounds:
    def __init__(self, root: Path, game: GameMap, symbols: Symbols) -> None:
        self.folder, self.game, self.symbols = root / FOLDER, game, symbols
        self.results: dict[str, tuple[int, int]] = {}
        self.parameters: dict[str, tuple[int, int]] = {}
        self.buffers: dict[tuple[str, int], int] = {}
        self.domains: list[Domain] = []
        self.infeasible: dict[str, set[tuple[int, str]]] = {}
        self.justified: set[str] = set()
        self.strict: dict[str, set[tuple[str, int]]] = {}
        self.mutants: dict[str, set[str]] = {}
        self.ours: dict[str, set[tuple[str, str, str]]] = {}
        for name, read in (
            ("ranges.txt", self._range),
            ("domains.txt", self._domain),
            ("infeasible.txt", self._outcome),
            ("justified.txt", self._excuse),
        ):
            for line, words in self._rows(name):
                try:
                    read(words)
                except ValueError as error:
                    raise Refused(self.folder / name, line, str(error)) from error

    def _rows(self, name: str) -> Iterator[tuple[int, list[str]]]:
        path = self.folder / name
        before, keys = "", {}
        for line, row in rows_of(path):
            key, mark, reason = row.partition(SEPARATOR)
            if not mark or not reason.strip() or REASON.fullmatch(reason) is None:
                raise Refused(path, line, "no reason of one printable sentence after the colon")
            if not any(re.fullmatch(form, key) for form in FORMS[name]):
                raise Refused(path, line, f"write {EXPECTED[name]}")
            if key in keys:
                raise Refused(path, line, f"the same line is at {path.name}:{keys[key]}")
            if row < before:
                raise Refused(path, line, "the lines are not sorted")
            before, keys[key] = row, line
            yield line, key.split()

    def _function(self, name: str) -> str:
        known = self.symbols.by_name.get(name)
        if known is None or not known.is_function:
            raise ValueError(f"{name} is not a function of {FOLDER}")
        return name

    def _range(self, words: list[str]) -> None:
        kind, name = words[0], words[1]
        low, high = int(words[2], 0), int(words[3], 0)
        if kind == "buffer":
            if high > LARGEST_BUFFER:
                raise ValueError(f"a buffer holds {LARGEST_BUFFER} bytes at most")
            self.buffers[self._function(name), low] = high
            return
        if low > high or low < -(1 << 31) or high >= 1 << 32:
            raise ValueError("the bounds are not a range of 32 bits")
        if kind == "result":
            self.results[self._function(name)] = low, high
        else:
            self.parameters[name] = low, high

    def _domain(self, words: list[str]) -> None:
        function = words[0] if words[0] == "*" else self._function(words[0])
        is_pointer, base = words[1].startswith("@"), words[1].removeprefix("@")
        known = self.symbols.by_name.get(base)
        if known is None and re.fullmatch(r"0x[0-9a-f]{8}", base) is None:
            raise ValueError(f"{base} is neither a symbol nor an address")
        address = int(base, 16) if known is None else known.address
        step, count, offset, length, top, *mask = (int(word, 0) for word in words[2:])
        bits = mask[0] if mask else 255
        if step < 1 or count < 1 or step * count > 1 << 22 or length < 1 or not 0 <= offset <= step - length:
            raise ValueError("the field is not inside its table")
        if not 0 <= top <= 255 or not 0 < bits <= 255 or top & ~bits:
            raise ValueError("the maximum is not a byte under its mask")
        row = " ".join([function, f"{'@' if is_pointer else ''}{address:#010x}", *(str(int(word, 0)) for word in words[2:])])
        self.domains.append(Domain(row, function, address, is_pointer, step, count, offset, length, top, bits))

    def _outcome(self, words: list[str]) -> None:
        name, address = self._function(words[0]), int(words[1], 16)
        function = self.game.function(self.symbols.by_name[name].place)
        if function is None or not function.address <= address < function.end:
            raise ValueError(f"{words[1]} is outside {name}")
        self.infeasible.setdefault(name, set()).add((address, words[2]))

    def _excuse(self, words: list[str]) -> None:
        name = self._function(words[1])
        if words[0] == "result":
            self.justified.add(name)
            return
        if words[0] == "mutant":
            self.mutants.setdefault(name, set()).add(words[2])
            return
        if words[0] == "ours":
            self.ours.setdefault(name, set()).add((words[2], words[3], words[4]))
            return
        function, at = self.game.function(self.symbols.by_name[name].place), int(words[-1], 16)
        if function is None or not function.address <= at < function.end:
            raise ValueError(f"{words[-1]} is outside {name}")
        if words[0] == "strict":
            self.strict.setdefault(name, set()).add((words[2], at))

    def layout(self, name: str, prototype: Prototype) -> Layout:
        kinds = [self._narrowed(kind, self.parameters.get(named)) for kind, named in zip(prototype.parameters, prototype.names, strict=True)]
        bare = lay_out(replace(prototype, parameters=tuple(kinds)))
        words = list(bare.words)
        for (function, rank), size in self.buffers.items():
            if function != name:
                continue
            at = [place for place, owner in enumerate(bare.ranks) if owner == rank]
            if len(at) != 1 or words[at[0]].form != "pointer":
                raise Refused(self.folder / "ranges.txt", 0, f"buffer {name} {rank} does not aim at a pointer")
            if size < words[at[0]].size:
                raise Refused(self.folder / "ranges.txt", 0, f"buffer {name} {rank} is smaller than its type")
            words[at[0]] = replace(words[at[0]], size=size, is_measured=True)
        return Layout(self._narrowed(bare.result, self.results.get(name)), tuple(words), bare.ranks)

    @staticmethod
    def _narrowed(kind: Kind, limits: tuple[int, int] | None) -> Kind:
        if limits is None or kind.form != "integer":
            return kind
        low, high = max(kind.low, limits[0]), min(kind.high, limits[1])
        if low > high:
            raise Refused("ranges.txt", 0, f"{limits[0]} to {limits[1]} is outside the type")
        return kind.within(low, high)

    def touching(self, name: str, cells: Iterable[int], seen: Iterable[str] = ()) -> list[str]:
        cells, named = tuple(cells), frozenset(seen)
        touched = (each for each in self.domains if self._touches(each, name, cells) or each.row in named)
        rows = [f"domain {each.row.split(' ', 1)[1]}" for each in touched]
        rows += [f"infeasible {address:#010x} {taken}" for address, taken in self.infeasible.get(name, ())]
        return sorted(rows)

    @staticmethod
    def _touches(domain: Domain, name: str, cells: tuple[int, ...]) -> bool:
        if domain.function != "*":
            return domain.function == name
        if domain.is_pointer:
            return domain.base in cells
        return any(domain.base <= cell < domain.base + domain.step * domain.count for cell in cells)
