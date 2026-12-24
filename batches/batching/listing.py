from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from batching.errors import Refused
from batching.files import digest_of, read_bytes
from batching.gamemap import Function, GameMap, Place, shown
from batching.launch import output_of

LARGEST_IMAGE = 4 << 20
ROW = re.compile(r"\s*(?P<at>[0-9a-f]+):\t(?P<word>[0-9a-f]{8}) \t(?P<text>[^@;]*)")
ALWAYS, NEVER = 14, 15
POOL_LOAD, HALF_POOL_LOAD = 0x051F0000, 0x005F0090


@dataclass(frozen=True)
class Line:
    at: int
    word: int
    text: str

    @property
    def condition(self) -> int:
        return self.word >> 28

    @property
    def target(self) -> int | None:
        if (self.word >> 25) & 7 != 5:
            return None
        far = (self.word & 0xFFFFFF) - ((self.word & 0x800000) << 1)
        return self.at + 8 + far * 4 + ((self.word >> 23) & 2 if self.condition == NEVER else 0)

    @property
    def is_call(self) -> bool:
        return self.target is not None and (self.condition == NEVER or bool(self.word >> 24 & 1))

    @property
    def is_load(self) -> bool:
        return (self.word >> 26) & 3 == 1 and bool(self.word >> 20 & 1)

    @property
    def literal(self) -> int | None:
        sign = 1 if self.word >> 23 & 1 else -1
        if self.condition != NEVER and self.word & 0x0F7F0000 == POOL_LOAD:
            return self.at + 8 + sign * (self.word & 0xFFF)
        if self.condition != NEVER and self.word & 0x0E5F0090 == HALF_POOL_LOAD and self.word & 0x60:
            return self.at + 8 + sign * ((self.word >> 4 & 0xF0) | self.word & 0xF)
        return None

    @property
    def leaves(self) -> bool:
        if self.target is not None:
            return not self.is_call
        name, _, operands = self.text.partition("\t")
        if name.startswith("bx") or name.startswith(("pop", "ldm")) and "pc}" in operands:
            return True
        return operands.startswith("pc,") and not name.startswith(("cmp", "cmn", "tst", "teq", "str", "msr"))


@dataclass(frozen=True)
class Listing:
    function: Function
    lines: dict[int, Line]
    reached: frozenset[int]
    literals: dict[int, int]
    tables: dict[int, tuple[int, ...]]

    @cached_property
    def targets(self) -> frozenset[int]:
        inside = range(self.function.address, self.function.end)
        found = [self.lines[at].target for at in self.reached if not self.lines[at].is_call]
        cases = [target for targets in self.tables.values() for target in targets]
        return frozenset(target for target in (*found, *cases) if target in inside)

    def word(self, address: int) -> int:
        return self.lines[address].word


def _table(jump: Line, first: int, cases: int, lines: dict[int, Line]) -> tuple[tuple[int, ...], set[int]]:
    entries = [lines[at] for at in range(first, first + 4 * cases, 4) if at in lines]
    if jump.is_load:
        return tuple(each.word for each in entries), {each.at for each in entries}
    leaps = {each.at: each.target for each in entries if each.target and not each.is_call and each.condition == ALWAYS}
    return tuple(leaps.get(each.at, each.at) for each in entries), set(leaps)


class Images:
    def __init__(self, folder: Path, game: GameMap) -> None:
        self.folder, self.game = folder, game
        self._lines: dict[str, dict[int, Line]] = {}

    def listings(self, functions: Sequence[Function]) -> dict[Place, Listing]:
        for module in sorted({each.module for each in functions}):
            wanted = [each for each in functions if each.module == module]
            self._disassemble(module, min(each.address for each in wanted), max(each.end for each in wanted))
        return {each.place: self._walk(each) for each in functions}

    def _disassemble(self, module: str, start: int, end: int) -> None:
        path, known = self.folder / f"{module}.bin", self.game.images[module]
        if digest_of(read_bytes(path, LARGEST_IMAGE)) != known.sha256:
            raise Refused(path, 0, "not the module that the map describes, write it with dqmj1-map images")
        command = ["arm-none-eabi-objdump", "-D", "-z", "-b", "binary", "-m", "armv5te", f"--adjust-vma={known.start:#x}"]
        command += [f"--start-address={start:#x}", f"--stop-address={end:#x}", str(path)]
        rows = (ROW.match(row) for row in output_of(command).splitlines())
        lines = [Line(int(row["at"], 16), int(row["word"], 16), row["text"].strip()) for row in rows if row]
        if [each.at for each in lines] != list(range(start, end, 4)):
            raise Refused(path, 0, f"objdump did not list every word from {start:#010x} to {end:#010x}")
        self._lines[module] = {each.at: each for each in lines}

    def _walk(self, function: Function) -> Listing:
        flow = self.game.flow(function.place)
        lines = {at: self._lines[function.module][at] for at in range(function.address, function.end, 4)}
        jumps = {int(each["address"], 16): (int(each["first"], 16), each["cases"]) for each in flow["jumps"]}
        todo, reached, literals, tables, pointers = [function.address], set(), {}, {}, set()
        while todo:
            at = todo.pop()
            if at in reached or at not in lines:
                continue
            reached.add(at)
            line = lines[at]
            if line.literal is not None and line.literal & ~3 in lines:
                literals[line.literal & ~3] = lines[line.literal & ~3].word
            if at in jumps:
                tables[at], skipped = _table(line, *jumps[at], lines)
                pointers |= skipped
                todo += tables[at]
            if line.leaves and line.target is not None:
                todo.append(line.target)
            if not line.leaves or line.condition != ALWAYS:
                todo.append(at + 4)
        self._compare(function, reached, set(literals) | pointers, lines, flow["unreached"])
        return Listing(function, lines, frozenset(reached), literals, tables)

    def _compare(
        self, function: Function, reached: set[int], held: set[int], lines: Iterable[int], islands: list[dict]
    ) -> None:
        named = {at for each in islands for at in range(int(each["address"], 16) & ~3, int(each["address"], 16) + each["size"], 4)}
        wrong = sorted(set(lines) - reached - held - named) + sorted(reached & (held | named))
        if wrong:
            told = ", ".join(f"{each:#010x}" for each in wrong[:4])
            raise Refused(self.folder, 0, f"{shown(function.place)}: the map does not say what {told} holds")
