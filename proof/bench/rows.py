from __future__ import annotations

import math
from collections.abc import Callable, Collection, Iterator, Mapping

from unicorn import Uc
from unicorn import arm_const as names

from bench.case import Case
from bench.final import place_of
from bench.flags import Setter, holds, setter_of
from bench.flowing import NARROW
from bench.loops import Graph, Instructions, loads_into
from bench.machine import Processor
from bench.watch import Gauge, Seen

ROW = "row-"
READ, MATCHED = "row read", "row equal"
MOST_TOLD = 20


class Tables:
    def __init__(self, instructions: Instructions, graph: Graph, tests: Collection[int]) -> None:
        self.instructions = instructions
        self.before: dict[int, set[int]] = {}
        for at, targets in graph.items():
            for each in targets:
                self.before.setdefault(each, set()).add(at)
        self.setters: dict[int, Setter] = {}
        self.loads: dict[int, tuple[int, ...]] = {}
        for test in tests:
            setter = setter_of(instructions[test]) if test else None
            loads = tuple(loads_into(instructions, self.before, test)) if setter is not None else ()
            if setter is not None and loads and not setter.is_chained:
                self.setters[test], self.loads[test] = setter, loads

    @property
    def sites(self) -> set[int]:
        return {load for loads in self.loads.values() for load in loads}


def ranks_of(seen: Collection[Seen], is_ours: bool) -> Iterator[tuple[int, int, bool]]:
    rows: dict[int, set[int]] = {}
    for each in seen:
        if each[0] == READ and each[1] == is_ours:
            rows.setdefault(each[2], set()).add(each[3])
    for site, held in rows.items():
        first = min(held)
        step = math.gcd(*(each - first for each in held)) or 1
        if len(held) > 1:
            yield from ((site, (each - first) // step, (MATCHED, is_ours, site, each) in seen) for each in sorted(held))


class Rows(Gauge):
    def __init__(self, processor: Processor, tables: Tables, is_ours: bool, is_constant: Callable[[int, int], bool], drawn: set[int], idle: set[int], pending: dict[Seen, int | None]) -> None:
        super().__init__(processor, 4 if any(each.size == 2 for each in tables.instructions.values()) else 8)
        self.tables, self.is_ours, self.is_constant, self.drawn = tables, is_ours, is_constant, drawn
        self.held: dict[int, int] = {}
        self.kept: set[int] = set()
        self.others: set[int] = set()
        self.known: dict[tuple[int, int], bool] = {}
        self.idle, self.pending = idle, pending
        sites = tables.sites - idle
        for address in sorted(sites | {test for test, loads in tables.loads.items() if sites & set(loads)}):
            self._hook(self._on, address)

    def begin(self, case: Case) -> None:
        super().begin(case)
        self.held = {}

    def _on(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        found, flags = self.tables.instructions[address], uc.reg_read(names.UC_ARM_REG_CPSR)
        if found.is_conditional and not holds(found.condition, flags):
            return
        if address in self.tables.setters and not self.tables.setters[address].distance(self.register, flags):
            matched = {(MATCHED, self.is_ours, load, self.held[load]) for load in self.tables.loads[address] if load in self.held}
            self.pending.update(dict.fromkeys(matched))
            self.now |= matched
        if found.raw.id in NARROW:
            self._load(address)

    def _load(self, address: int) -> None:
        raw = self.tables.instructions[address].raw
        place = place_of(raw, self.register)
        self.held.pop(address, None)
        if place not in self.known:
            self.known[place] = self.is_constant(*place)
        if not self.known[place]:
            self.others.add(address)
            return
        self.kept.add(address)
        self.held[address] = place[0]
        self.now.add((READ, self.is_ours, address, place[0]))
        size, is_signed = NARROW[raw.id]
        value = int.from_bytes(self.processor.read(*place), "little", signed=is_signed or size == 4)
        self.drawn |= {value - 1, value, value + 1}
        self.pending.setdefault((MATCHED, self.is_ours, address, place[0]), value)


def left_in(seen: Collection[Seen], is_ours: bool) -> frozenset[tuple[int, str]]:
    return frozenset((site, f"{ROW}{rank}") for site, rank, is_met in ranks_of(seen, is_ours) if not is_met)


def told_rows(owed: Mapping[int, list[int]]) -> list[str]:
    found = []
    for site, ranks in sorted(owed.items()):
        shown = ", ".join(f"{ROW}{rank}" for rank in sorted(ranks)[:MOST_TOLD])
        left = len(ranks) - MOST_TOLD
        found.append(f"never seen: {site:#010x} {shown}{f' and {left} more' if left > 0 else ''}")
    return found
