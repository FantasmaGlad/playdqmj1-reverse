from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from bench.errors import Refused
from bench.gamemap import GameMap
from bench.given import Given
from bench.layout import Layout, lay_out
from bench.symbols import FOLDER, Symbols, rows_of
from bench.types import Kind, Prototype

NUMBER = r"-?(?:0x[0-9a-f]+|\d+)"
SEPARATOR = " : "
REASON = re.compile(r"[\x20-\x7e]{1,300}")
LARGEST_BUFFER = 0x3000
WHOLE, OR, UNSWEPT, SILENT = "whole", "or", "unswept", "silent"
ROWS, WITHIN, OR_NULL, LARGEST_TABLE = "rows", "within", "or-null", 1 << 22
PASSED = frozenset(("r2", "r3"))
EXPECTED = {
    "ranges.txt": "result <function> <min> <max>, parameter <name> <min> <max> or buffer <function> <rank> <bytes>, or rows <function> <base or @pointer> <step> <count> [within <min> <max>] [or-null]",
    "domains.txt": "<function or *> <base or @pointer> <step> <count> <offset> <length>, then <maximum> [mask] of each byte, or whole <maximum> [or <value>]",
    "infeasible.txt": "<function> 0x<address> <taken, passed, equal, bit-rank, above-rank, last-rank, row-rank or silent>",
    "justified.txt": "result <function>, strict <function> <cell> <call>, access <function> 0x<address>, mutant <function> <16 digits>, unset <function> <r2 to r11, or stack-bytes under the entry> or ours <function> <16 digits> <place> <outcome>",
}
FORMS = {
    "ranges.txt": (
        rf"(?:result|parameter) \w+ {NUMBER} {NUMBER}",
        r"buffer \w+ \d+ [1-9]\d*",
        rf"rows \w+ @?\w+ {NUMBER} {NUMBER}(?: within {NUMBER} {NUMBER})?(?: or-null)?",
    ),
    "domains.txt": (rf"(?:\w+|\*) @?\w+(?: {NUMBER}){{5,6}}", rf"(?:\w+|\*) @?\w+(?: {NUMBER}){{4}} whole {NUMBER}(?: or {NUMBER})?"),
    "infeasible.txt": (r"\w+ 0x[0-9a-f]{8} (?:taken|passed|equal|bit-[12]?\d|bit-3[01]|above-\d{1,2}|last-\d{1,2}|row-\d{1,5}|silent)",),
    "justified.txt": (
        r"result \w+",
        r"strict \w+ \S+ 0x[0-9a-f]{8}",
        r"access \w+ 0x[0-9a-f]{8}",
        r"mutant \w+ [0-9a-f]{16}",
        r"unset \w+ (?:r[2-9]|r1[01]|stack-[1-9]\d{0,4})",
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
    mask: int = 255
    is_whole: bool = False
    apart: int | None = None

    @property
    def highest(self) -> int:
        if self.is_whole:
            return self.top if self.apart is None else self.apart
        return ~self.mask & 255 | self.top

    def clip(self, value: int) -> int:
        if self.is_whole and value != self.apart and value > self.top:
            return self.top if value & 1 else value % (self.top + 1)
        if self.is_whole:
            return value
        return value if value & self.mask <= self.top else value & ~self.mask & 255 | self.top

    def holds(self, address: int, base: int) -> bool:
        past = address - base & 0xFFFFFFFF
        return 0 <= past < self.step * self.count and self.offset <= past % self.step < self.offset + self.length

    def start(self, address: int, base: int) -> int:
        return address - (address - base) % self.step + self.offset

    def fitted(self, cell: tuple[int, int, int], rank: int, base: int) -> int:
        address, value, size = cell
        length = self.length if self.is_whole else 1
        if self.is_whole and (self.start(address + rank, base) != address + rank or rank + length > size):
            return value
        field = (1 << 8 * length) - 1
        return value & ~(field << 8 * rank) | self.clip(value >> 8 * rank & field) << 8 * rank


def most_in(domains: Iterable[Domain], address: int, size: int) -> int | None:
    most, inside, is_held = [255] * size, [], False
    for each in domains:
        for rank in (rank for rank in range(size) if each.holds(address + rank, each.base)):
            is_held, start = True, each.start(address + rank, each.base) - address if each.is_whole else rank
            if each.is_whole and start >= 0 and start + each.length <= size:
                inside.append((8 * start, (1 << 8 * each.length) - 1, each.highest))
            else:
                most[rank] = min(most[rank], each.highest >> 8 * (rank - start))
    total = sum(byte << 8 * rank for rank, byte in enumerate(most))
    for shift, field, highest in inside:
        total -= max(0, (total >> shift & field) - highest) << shift
    return total if is_held else None


def _byte_field(words: list[str]) -> tuple[int, int]:
    top, bits = int(words[0], 0), int(words[1], 0) if len(words) > 1 else 255
    if not 0 <= top <= 255 or not 0 < bits <= 255 or top & ~bits:
        raise ValueError("the maximum is not a byte under its mask")
    return top, bits


def _whole_field(address: int, step: int, offset: int, length: int, words: list[str]) -> tuple[int, int, bool, int | None]:
    top, apart, past = int(words[0], 0), int(words[2], 0) if len(words) > 1 else None, 1 << 8 * length
    if length not in (1, 2, 4):
        raise ValueError("a whole field holds 1, 2 or 4 bytes")
    if (address + offset) % length or step % length:
        raise ValueError("a whole field stands at a multiple of its length")
    if not 0 <= top < past - 1:
        raise ValueError("the maximum bounds nothing")
    if apart is not None and not top < apart < past:
        raise ValueError("the value apart is not above the maximum or does not fit")
    return top, 255, True, apart


class Bounds:
    def __init__(self, root: Path, game: GameMap, symbols: Symbols) -> None:
        self.folder, self.game, self.symbols = root / FOLDER, game, symbols
        self.results: dict[str, tuple[int, int]] = {}
        self.parameters: dict[str, tuple[int, int]] = {}
        self.buffers: dict[tuple[str, int], int] = {}
        self.rows: dict[str, Given] = {}
        self.domains: list[Domain] = []
        self.infeasible: dict[str, set[tuple[int, str]]] = {}
        self.justified: set[str] = set()
        self.strict: dict[str, set[tuple[str, int]]] = {}
        self.mutants: dict[str, set[str]] = {}
        self.ours: dict[str, set[tuple[str, str, str]]] = {}
        self.unswept: dict[str, set[tuple[str, str, str]]] = {}
        self.unset: dict[str, set[str]] = {}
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

    def _based(self, word: str) -> tuple[int, bool]:
        is_pointer, base = word.startswith("@"), word.removeprefix("@")
        known = self.symbols.by_name.get(base)
        if known is None and re.fullmatch(r"0x[0-9a-f]{8}", base) is None:
            raise ValueError(f"{base} is neither a symbol nor an address")
        return int(base, 16) if known is None else known.address, is_pointer

    def _add_rows(self, words: list[str]) -> None:
        name, (base, is_pointer) = self._function(words[1]), self._based(words[2])
        step, count = int(words[3], 0), int(words[4], 0)
        within = (int(words[6], 0), int(words[7], 0)) if WITHIN in words else None
        if name in self.rows:
            raise ValueError(f"{name} has two lines of rows")
        if step < 1 or count < 1 or step * count > LARGEST_TABLE or base % 4:
            raise ValueError("the rows are not a table")
        if within is not None and within[0] > within[1]:
            raise ValueError("the bounds of the argument are not a range")
        self.rows[name] = Given(name, " ".join(words), base, is_pointer, step, count, words[-1] == OR_NULL, within)

    def _range(self, words: list[str]) -> None:
        kind, name = words[0], words[1]
        if kind == ROWS:
            self._add_rows(words)
            return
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
        address, is_pointer = self._based(words[1])
        step, count, offset, length = (int(word, 0) for word in words[2:6])
        if step < 1 or count < 1 or step * count > LARGEST_TABLE or length < 1 or not 0 <= offset <= step - length:
            raise ValueError("the field is not inside its table")
        most = _whole_field(address * (not is_pointer), step, offset, length, words[7:]) if words[6] == WHOLE else _byte_field(words[6:])
        row = " ".join([function, f"{'@' if is_pointer else ''}{address:#010x}", *(word if word in (WHOLE, OR) else str(int(word, 0)) for word in words[2:])])
        self.domains.append(Domain(row, function, address, is_pointer, step, count, offset, length, *most))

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
        if words[0] == "unset":
            self._add_unset(name, words[2])
            return
        if words[0] == "ours":
            held = self.unswept if words[4].partition(":")[0] == UNSWEPT else self.ours
            held.setdefault(name, set()).add((words[2], words[3], words[4]))
            return
        function, at = self.game.function(self.symbols.by_name[name].place), int(words[-1], 16)
        if function is None or not function.address <= at < function.end:
            raise ValueError(f"{words[-1]} is outside {name}")
        if words[0] == "strict":
            self.strict.setdefault(name, set()).add((words[2], at))

    def _add_unset(self, name: str, place: str) -> None:
        function = self.game.function(self.symbols.by_name[name].place)
        if place not in PASSED and place.startswith("r") and (function is None or place not in function.flow.unusual):
            raise ValueError(f"the map does not say that {name} reads {place} before writing it")
        if not place.startswith("r") and int(place.removeprefix("stack-")) % 4:
            raise ValueError("a word of the stack is at a multiple of 4")
        self.unset.setdefault(name, set()).add(place)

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
        given = self.rows.get(name)
        if given is not None and bare.result.form != "pointer":
            raise Refused(self.folder / "ranges.txt", 0, f"{given.row}: the function gives no pointer")
        return Layout(self._narrowed(bare.result, self.results.get(name)), tuple(words), bare.ranks, bare.is_variadic, given)

    @staticmethod
    def _narrowed(kind: Kind, limits: tuple[int, int] | None) -> Kind:
        if limits is None or kind.form != "integer":
            return kind
        low, high = max(kind.low, limits[0]), min(kind.high, limits[1])
        if low > high:
            raise Refused("ranges.txt", 0, f"{limits[0]} to {limits[1]} is outside the type")
        return kind.within(low, high)

    def reaching_all(self) -> list[str]:
        rows = [each.row for each in self.domains if each.function == "*"]
        return rows + [f"unset {owner} {place}" for owner, places in self.unset.items() for place in places]

    def touching(self, name: str, cells: Iterable[int], seen: Iterable[str] = ()) -> list[str]:
        cells, named = tuple(cells), frozenset(seen)
        touched = (each for each in self.domains if self._touches(each, name, cells) or each.row in named)
        rows = [f"domain {each.row.split(' ', 1)[1]}" for each in touched]
        rows += [row for owner in sorted(self.unset) for place in self.unset[owner] if (row := f"unset {owner} {place}") in named or owner == name]
        rows += [f"infeasible {address:#010x} {taken}" for address, taken in self.infeasible.get(name, ())]
        return sorted(rows)

    @staticmethod
    def _touches(domain: Domain, name: str, cells: tuple[int, ...]) -> bool:
        if domain.function != "*":
            return domain.function == name
        if domain.is_pointer:
            return domain.base in cells
        return any(domain.base <= cell < domain.base + domain.step * domain.count for cell in cells)
