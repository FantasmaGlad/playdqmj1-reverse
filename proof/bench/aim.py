from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from bench.case import ANSWERS, Call, Case
from bench.inputs import with_cell
from bench.layout import REGISTERS
from bench.types import Kind
from bench.watch import Watch

if TYPE_CHECKING:
    from bench.search import Search

WANTED = (0, 1, -1)
STEPS = (1, 4096)
MOST_ROUNDS = 3
MOST_DESCENT = 10
MOST_PLAYS = 400
MOST_SOFT_PLAYS = 60
WORD = (1 << 32) - 1
LOWEST = 0x01000000


@dataclass(frozen=True)
class Knob:
    kind: str
    at: int
    size: int
    low: int = -(1 << 31)
    high: int = WORD

    def turned(self, case: Case, value: int) -> Case | None:
        if not self.low <= value <= self.high:
            return None
        if self.kind == "register":
            return replace(case, registers=(*case.registers[: self.at], value, *case.registers[self.at + 1 :]))
        if self.kind == "stack":
            return replace(case, stack=(*case.stack[: self.at], value, *case.stack[self.at + 1 :]))
        if self.kind == "answer":
            return replace(case, answers=(*case.answers[: self.at], value, *case.answers[self.at + 1 :]))
        if self.kind == "fill":
            whole = b"".join(case.fills)
            whole = whole[: self.at] + (value & WORD).to_bytes(4, "little") + whole[self.at + 4 :]
            width = len(case.fills[0])
            return replace(case, fills=tuple(whole[at : at + width] for at in range(0, len(whole), width)))
        return with_cell(case, (self.at, value & (1 << 8 * self.size) - 1, self.size))


def _limits(kind: Kind) -> tuple[int, int]:
    return (kind.low, kind.high) if kind.form == "integer" else (-(1 << 31), WORD)


class Aim:
    def __init__(self, search: Search) -> None:
        self.search, self.subject = search, search.subject
        self.plays = self.most = self.turn = 0

    @property
    def watch(self) -> Watch:
        return self.subject.watch

    def run(self) -> None:
        for address in sorted(self.watch.flags.setters.keys() & self.watch.flags.feeds.keys()):
            for wanted in WANTED:
                if self.search.is_over or self.search.is_late:
                    return
                goal = "near", address, wanted
                if goal in self.watch.coverage.seen or goal in self.search.given_up:
                    continue
                self.plays, self.most = 0, MOST_SOFT_PLAYS if wanted else MOST_PLAYS
                self._solve(address, wanted)
                if wanted:
                    self.search.given_up.add(goal)

    def _solve(self, address: int, wanted: int) -> None:
        for _ in range(MOST_ROUNDS):
            closest = self.watch.closest.get(address)
            if closest is None:
                return
            before, self.turn = closest.distance, closest.turn
            distance = self._distance(closest.case, address)
            if distance is None:
                return
            for knob, value in list(self._knobs(closest.case)):
                if self._turn(closest.case, knob, value, distance, address, wanted):
                    return
                if self.plays > self.most or self.search.is_late:
                    return
            if abs(self.watch.closest[address].distance) >= abs(before):
                return

    def _distance(self, case: Case | None, address: int) -> int | None:
        self.plays += 1
        if case is None:
            return None
        _, outcome = self.subject.settled(case)
        turns = self.watch.distances.get(address, [])
        return None if outcome.fault or self.turn >= len(turns) else turns[self.turn]

    def _knobs(self, case: Case) -> Iterator[tuple[Knob, int]]:
        words, original, is_fixed = self.subject.layout.words, self.subject.original, self.search.inputs.is_fixed
        calls = sum(isinstance(event, Call) for event in original.events)
        cells = [(address, size) for address, size in self.subject.cells() if address >= LOWEST and not is_fixed(address)]
        held = {cell: original.given(*cell) for cell in cells}
        for word, kind in enumerate(words):
            if kind.form == "pointer":
                continue
            if word < REGISTERS:
                yield Knob("register", word, 4, *_limits(kind)), case.registers[word]
            else:
                yield Knob("stack", word - REGISTERS, 4, *_limits(kind)), case.stack[word - REGISTERS]
        for rank in range(min(calls, ANSWERS)):
            yield Knob("answer", rank, 4), case.answers[rank]
        for (address, size), value in held.items():
            if size < 4 or not 0x02000000 <= value < 0x02400000:
                yield Knob("cell", address, size), value
        if calls:
            whole = b"".join(case.fills)
            for at in range(0, len(whole), 4):
                yield Knob("fill", at, 4), int.from_bytes(whole[at : at + 4], "little", signed=True)

    def _turn(self, case: Case, knob: Knob, value: int, distance: int, address: int, wanted: int) -> bool:
        for step in STEPS:
            moved = self._distance(knob.turned(case, value + step), address)
            if moved is not None and moved != distance:
                return self._descend(case, knob, (value, distance), (value + step, moved), address, wanted)
        return False

    def _descend(
        self, case: Case, knob: Knob, first: tuple[int, int], second: tuple[int, int], address: int, wanted: int
    ) -> bool:
        for _ in range(MOST_DESCENT):
            if second[1] == wanted:
                for value in (second[0], second[0] - 1, second[0] + 1):
                    turned = knob.turned(case, value)
                    if turned is not None:
                        self.search.judge(turned)
                return ("near", address, wanted) in self.watch.coverage.seen
            if first[1] == second[1] or self.plays > self.most:
                return False
            slope = (second[1] - first[1]) / (second[0] - first[0])
            value = second[0] + round((wanted - second[1]) / slope)
            if value in (first[0], second[0]):
                value = second[0] + (1 if (wanted - second[1]) / slope > 0 else -1)
            distance = self._distance(knob.turned(case, value), address)
            if distance is None:
                return False
            first, second = second, (value, distance)
        return False
