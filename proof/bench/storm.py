from __future__ import annotations

import bisect
import random
import time
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, replace

from capstone import arm

from bench.case import Call, Case, Cell
from bench.inputs import MEMORY, MEMORY_END, Inputs
from bench.machine import TOO_MANY_CALLS
from bench.memory import STOP
from bench.objects import POINTERS
from bench.subject import Subject

MOST_CALLS = 20
TRIES = 6
LEAST_VALID = 3
MOST_TRIED = 40
WHOLE = 3_000
MOST_SECONDS = 100.0
LARGEST_OBJECT = 0x10000

type Key = tuple[str, int]
type Bases = list[tuple[int, str]]


class Reach:
    def __init__(self, subject: Subject) -> None:
        self.subject = subject
        self._zones: dict[int, tuple[tuple[int, int], ...]] = {}
        self._named: dict[int, tuple[str, bool]] = {}
        self._data = sorted((symbol.address, symbol.name) for symbol in subject.bench.symbols.data())
        symbols, variables = subject.bench.symbols.by_name, subject.unit.types.variables
        self.objects = sorted(
            (symbols[name].address, variable.size, variable.step, name)
            for name, variable in variables.items()
            if name in symbols and not symbols[name].is_function
        )

    def zones(self, callee: int) -> tuple[tuple[int, int], ...]:
        if callee not in self._zones:
            self._zones[callee] = tuple(sorted({self._zone(address) for address in self._written(callee)}))
        return self._zones[callee]

    def _written(self, callee: int) -> set[int]:
        found: set[int] = set()
        seen: set[int] = set()
        todo = [callee]
        while todo:
            address = todo.pop()
            if address in seen:
                continue
            seen.add(address)
            function = self.subject.callee(address)
            if function is not None:
                found |= function.writes
                todo.extend(called for _, called in function.calls)
        return found

    def _zone(self, address: int) -> tuple[int, int]:
        for start, size, _, _ in self.objects:
            if start <= address < start + size:
                return start, start + size
        return address, address + 4

    def label(self, address: int, bases: Bases) -> str:
        if address not in self._named:
            self._named[address] = self._name(address)
        name, is_object = self._named[address]
        if is_object:
            return name
        near = [(value, given) for value, given in bases if value <= address < value + LARGEST_OBJECT]
        if near:
            value, given = max(near)
            return f"{given}+{address - value:#x}"
        return name

    def _name(self, address: int) -> tuple[str, bool]:
        for start, size, step, name in self.objects:
            if start <= address < start + size:
                return f"{name}[]+{(address - start) % step:#x}" if step else f"{name}+{address - start:#x}", True
        for start, given in self.subject.given:
            if start <= address < start + given.size:
                return f"{given.name}[]+{(address - start) % given.step:#x}", True
        rank = bisect.bisect_right(self._data, (address, "~")) - 1
        if rank >= 0 and address - self._data[rank][0] < LARGEST_OBJECT:
            start, name = self._data[rank]
            return f"{name}+{address - start:#x}", False
        return f"{address:#010x}", False


def bases_of(case: Case) -> Bases:
    given = [(value, f"argument{rank}") for rank, value in enumerate((*case.registers, *case.stack)) if value >= POINTERS[0]]
    return [*given, (POINTERS[2], "result")]


def stormy(reach: Reach, inputs: Inputs, calls: list[Call], cells: list[tuple[int, int]]) -> dict[int, tuple[Cell, ...]]:
    found, rng = {}, inputs.rng
    for rank, call in enumerate(calls[:MOST_CALLS]):
        zones = reach.zones(call.callee)
        hit = [cell for cell in cells if any(low <= cell[0] < high for low, high in zones)]
        if hit and rng.random() < 0.4:
            address, size = rng.choice(hit)
            value = inputs.constant() if rng.random() < 0.75 else rng.getrandbits(8 * size)
            found[rank] = (reach.subject.repairs.admitted((address, value, size)),)
    return found


@dataclass(frozen=True)
class Visit:
    case: Case
    rank: int
    key: Key
    cell: Cell
    is_one_sided: bool


@dataclass
class Trials:
    valid: int = 0
    tried: int = 0
    is_one_sided: bool = False


class Strict:
    def __init__(self, subject: Subject, cases: list[Case], seed: int, again: Callable[[Subject, Case], str | None]) -> None:
        self.subject, self.cases, self.again = subject, cases, again
        self.inputs, self.reach = Inputs(subject, random.Random(seed)), Reach(subject)
        self.trials: dict[Key, Trials] = {}
        self.found: dict[Key, str] = {}
        self.played = 0

    def run(self, seconds: float, only: Collection[Key] | None = None) -> bool:
        end = time.monotonic() + seconds
        visits = [visit for case in self.cases for visit in self._visits(replace(case, storm={})) if only is None or visit.key in only]
        self.inputs.rng.shuffle(visits)
        by_key: dict[Key, list[Visit]] = {}
        for visit in visits:
            by_key.setdefault(visit.key, []).append(visit)
        balanced = min(TRIES, max(1, WHOLE // max(1, len(by_key))))
        for key, same in by_key.items():
            trials = self.trials[key] = Trials(is_one_sided=any(visit.is_one_sided for visit in same))
            same.sort(key=lambda visit: not visit.is_one_sided)
            most = MOST_TRIED if trials.is_one_sided else balanced
            while key not in self.found and trials.valid < most and trials.tried < 2 * MOST_TRIED:
                if time.monotonic() > end:
                    return False
                self._try(same[trials.tried % len(same)], trials)
        return True

    def unproved(self) -> list[Key]:
        return sorted(key for key, trials in self.trials.items() if trials.valid < (LEAST_VALID if trials.is_one_sided else 1) and key not in self.found)

    def expected(self) -> set[Key]:
        return self.found.keys() | {key for key, trials in self.trials.items() if trials.is_one_sided}

    def _visits(self, case: Case) -> Iterator[Visit]:
        verdict = self.subject.compare(case)
        if verdict.discarded or verdict.difference:
            return
        sites = [self.site(event) for event in verdict.original.events if isinstance(event, Call)]
        bases = bases_of(case)
        for (address, size), rank, is_one_sided in self.subject.read_after_calls():
            cell = address, self.subject.original.given(address, size), size
            yield Visit(case, rank, (self.reach.label(address, bases), sites[rank]), cell, is_one_sided)

    def site(self, call: Call) -> int:
        if call.site & ~1 != STOP:
            return (call.site & ~1) - 4
        for address, found in self.subject.code.instructions.items():
            if found.raw.id == arm.ARM_INS_B and found.raw.operands[0].imm & ~1 == call.callee:
                return address
        leaving = (address for address, found in self.subject.code.instructions.items() if not found.edges)
        return next(leaving, self.subject.function.address)

    def _value(self, turn: int, held: int, size: int) -> int:
        rng = self.inputs.rng
        if size == 4 and MEMORY <= held < MEMORY_END and not held % 4:
            return rng.choice((held + 4, held + 8, held + 0x20, *(base + 4 * rng.randrange(8) for base in POINTERS)))
        if turn % 3 == 2:
            return rng.randrange(8)
        return self.inputs.constant() if turn % 3 else rng.getrandbits(8 * size)

    def _try(self, visit: Visit, trials: Trials) -> None:
        address, held, size = visit.cell
        trials.tried += 1
        changed = self.subject.repairs.admitted((address, self._value(trials.tried, held, size), size))
        if changed[1] >> 8 * (address - changed[0]) & (1 << 8 * size) - 1 == held:
            return
        case = replace(visit.case, storm={visit.rank: (changed,)})
        self.played += 1
        verdict = self.subject.compare(case)
        if verdict.discarded == TOO_MANY_CALLS and trials.valid < LEAST_VALID:
            case = replace(case, is_long=True)
            verdict = self.subject.compare(case)
        if verdict.discarded:
            return
        trials.valid += 1
        if verdict.difference is not None:
            difference = self.again(self.subject, case)
            if difference is not None:
                self.found[visit.key] = difference
