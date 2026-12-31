from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from capstone import arm

from bench.case import ANSWERS, Call, Case, Outcome
from bench.flags import holds
from bench.height import OWED, Climb
from bench.inputs import with_cell
from bench.layout import REGISTERS
from bench.loops import flags_after
from bench.turns import Fine
from bench.types import Kind
from bench.watch import Coverage, Gauge

if TYPE_CHECKING:
    from bench.final import Final
    from bench.follow import Follow
    from bench.search import Search
    from bench.subject import Subject

WANTED = (0, 1, -1)
STEPS = (1, 4096)
FINE_STEPS = tuple(sign << rank for rank in range(17) for sign in (1, -1))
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


class Theirs:
    def __init__(self, subject: Subject) -> None:
        self.subject = subject

    @property
    def gauge(self) -> Gauge:
        return self.subject.watch

    @property
    def fine(self) -> Mapping[int, Fine]:
        return self.subject.fine

    def setters(self) -> Iterable[int]:
        return (self.subject.flags.setters.keys() & self.subject.flags.feeds.keys()) | {-address for address in self.fine}

    def wanted(self, address: int) -> Iterable[int]:
        return sorted(self.fine[-address].wanted) if address < 0 else WANTED

    def is_met(self, address: int, wanted: int) -> bool:
        if address < 0:
            return ("fine", -address, self.fine[-address].wanted[wanted]) in self.subject.coverage.seen
        return ("near", address, wanted) in self.subject.coverage.seen

    def is_hopeless(self, _address: int) -> bool:
        return True

    def is_glimpsed(self, address: int, wanted: int) -> bool:
        return ("near", address, wanted) in self.subject.glimpsed.seen

    def steps(self, address: int) -> Iterable[int]:
        return FINE_STEPS if address < 0 else STEPS

    def arm(self) -> None:
        return

    def aimed(self, _address: int) -> list[tuple[int, int]]:
        return []

    def play(self, case: Case) -> Outcome:
        return self.subject.settled(case)[1]

    def cells(self) -> list[tuple[int, int]]:
        return self.subject.cells()


class Mine(Theirs):
    @property
    def gauge(self) -> Follow:
        return self.subject.follow

    def setters(self) -> Iterable[int]:
        return [address for address in (*self.gauge.aims, *self.gauge.entries) if address in self.gauge.closest]

    def wanted(self, address: int) -> Iterable[int]:
        return sorted(self.gauge.entries.get(address, WANTED))

    def is_met(self, address: int, wanted: int) -> bool:
        return self.gauge.is_met(address, wanted, self.subject.coverage)

    def is_glimpsed(self, address: int, wanted: int) -> bool:
        return self.gauge.is_met(address, wanted, Coverage(self.subject.glimpsed.seen))

    def play(self, case: Case) -> Outcome:
        case, original = self.subject.settled(case)
        return original if not original.is_measured else self.subject.play_ours(case)

    def cells(self) -> list[tuple[int, int]]:
        cells = self.subject.cells()
        return cells + self.subject.cells_of_ours(cells)


class Rising(Theirs):
    def __init__(self, subject: Subject, rank: int) -> None:
        super().__init__(subject)
        self.rank = rank

    @property
    def gauge(self) -> Climb:
        return self.subject.climbs[self.rank]

    def setters(self) -> Iterable[int]:
        return [key for key in self.gauge.keys if key in self.gauge.closest]

    def is_hopeless(self, address: int) -> bool:
        return not self.gauge.closest[address].distance

    def width(self, address: int) -> int:
        return self.gauge.keys[address][2].cut.width

    def wanted(self, address: int) -> Iterable[int]:
        return 1 << self.width(address), -1 << self.width(address)

    def steps(self, address: int) -> Iterable[int]:
        width = self.width(address)
        return tuple(sign << rank for rank in (width, min(width + 4, 31), 0) for sign in (1, -1))

    def is_met(self, address: int, wanted: int) -> bool:
        at, name, reach = self.gauge.keys[address]
        goal, subject = self.gauge.goal(at, name), self.subject
        is_due = not reach.cut.is_lent or (OWED, *goal) in subject.coverage.seen
        return not is_due or goal in subject.coverage.seen | subject.left_out or goal[1:] in subject.infeasible

    def is_glimpsed(self, address: int, wanted: int) -> bool:
        return self.gauge.goal(*self.gauge.keys[address][:2]) in self.subject.glimpsed.seen

    def play(self, case: Case) -> Outcome:
        case, original = self.subject.settled(case)
        if not original.is_measured:
            return original
        ours = self.subject.play_ours(case)
        return ours if self.rank else original

    def cells(self) -> list[tuple[int, int]]:
        cells = self.subject.cells()
        return cells + self.subject.cells_of_ours(cells)


class Finishing(Rising):
    @property
    def gauge(self) -> Final:
        return self.subject.finals[self.rank]

    def arm(self) -> None:
        self.gauge.arm()

    def is_hopeless(self, _address: int) -> bool:
        return True

    def wanted(self, address: int) -> Iterable[int]:
        branch, side = self.gauge.keys[address]
        return [wanted for wanted in WANTED if holds(branch.condition, flags_after(arm.ARM_INS_CMP, wanted & WORD, 0)) == side][:1]

    def steps(self, _address: int) -> Iterable[int]:
        return STEPS

    def is_met(self, address: int, wanted: int) -> bool:
        branch, side = self.gauge.keys[address]
        goal = self.gauge.goal(branch.at, branch.name(side))
        return goal in self.subject.coverage.seen or goal not in self.subject.owed(self.subject.coverage.seen)

    def is_glimpsed(self, address: int, wanted: int) -> bool:
        return False

    def cells(self) -> list[tuple[int, int]]:
        return [cell for cell in dict.fromkeys(cell for held in self.gauge.aimed.values() for cell in held) if self.subject.is_cell(cell[0])]

    def aimed(self, address: int) -> list[tuple[int, int]]:
        return self.gauge.aimed.get(address, [])


def sides_of(subject: Subject) -> tuple[Theirs, ...]:
    mine = () if subject.follow is None else (Mine(subject),)
    finishing = () if subject.through else (Finishing(subject, 0), Finishing(subject, 1))
    return Theirs(subject), *mine, Rising(subject, 0), Rising(subject, 1), *finishing


class Aim:
    def __init__(self, search: Search, side: Theirs) -> None:
        self.search, self.subject, self.side = search, search.subject, side
        self.plays = self.most = self.turn = 0

    def run(self) -> None:
        for address in sorted(self.side.setters()):
            for wanted in self.side.wanted(address):
                if self.search.is_over or self.search.is_late:
                    return
                goal = "near", address, wanted
                if self.side.is_met(address, wanted) or goal in self.search.given_up:
                    continue
                is_soft = bool(wanted) or self.side.is_glimpsed(address, wanted)
                is_brief = is_soft and (address > 0 or self.subject.through)
                self.plays, self.most = 0, MOST_SOFT_PLAYS if is_brief else MOST_PLAYS
                self._solve(address, wanted)
                if is_soft and self.side.is_hopeless(address):
                    self.search.given_up.add(goal)

    def _solve(self, address: int, wanted: int) -> None:
        for _ in range(MOST_ROUNDS):
            closest = self.side.gauge.closest.get(address)
            if closest is None:
                return
            before, self.turn = closest.distance, closest.turn
            distance = self._distance(closest.case, address)
            if distance is None:
                return
            for knob, value in self._ordered(closest.case, address):
                if self._turn(closest.case, knob, value, distance, address, wanted):
                    return
                if self.plays > self.most or self.search.is_late:
                    return
            if abs(self.side.gauge.closest[address].distance) >= abs(before):
                return

    def _distance(self, case: Case | None, address: int) -> int | None:
        self.plays += 1
        if case is None:
            return None
        outcome = self.side.play(case)
        turns = self.side.gauge.distances.get(address, [])
        return None if not outcome.is_measured or self.turn >= len(turns) else turns[self.turn]

    def _ordered(self, case: Case, address: int) -> list[tuple[Knob, int]]:
        first = self.side.aimed(address)
        return sorted(self._knobs(case), key=lambda each: each[0].kind != "cell" or (each[0].at, each[0].size) not in first) if first else list(self._knobs(case))

    def _knobs(self, case: Case) -> Iterator[tuple[Knob, int]]:
        words, original, is_fixed = self.subject.layout.words, self.subject.original, self.search.inputs.is_fixed
        calls = sum(isinstance(event, Call) for event in original.events)
        cells = [(address, size) for address, size in self.side.cells() if address >= LOWEST and not is_fixed(address)]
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
        for step in self.side.steps(address):
            moved = self._distance(knob.turned(case, value + step), address)
            if moved is not None and moved != distance:
                is_met = self._descend(case, knob, (value, distance), (value + step, moved), address, wanted)
                if is_met or address > 0 or self.plays > self.most:
                    return is_met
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
                return self.side.is_met(address, wanted)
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
