from __future__ import annotations

import bisect
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace

import capstone
from capstone import arm

from bench.above import ABOVE, Height, heights_of
from bench.decode import CALLS, PC, STRANGE, Edge, Instruction, Words
from bench.flags import CARRY, CHAINED, DIFFERENCES, NEGATIVE, OVERFLOW, ZERO, Operand, Setter, holds, setter_of
from bench.flowing import Flowing, Known
from bench.held import Guard, Linear
from bench.levels import LEVEL, NOUGHT, all_on_zero, by_feeder, gathered, is_on_zero, levels_of, sides_of, without_reader
from bench.loops import LAST, Lasts, graph_of
from bench.program import LARGEST_PROGRAM, OURS, Placed
from bench.rows import ROW, Tables
from bench.spans import span_of
from bench.turns import BIT, REFINED, SAME, Pick, Test
from bench.values import BELOW, FIRST_NEW, LOADS, UNDER, Values

ANY = frozenset(flags << 28 for flags in range(16) if flags << 28 & (NEGATIVE | ZERO) != NEGATIVE | ZERO)
APART = frozenset(each for each in ANY if not each & ZERO or each & CARRY and not each & OVERFLOW)
FROM_NOUGHT = frozenset(each for each in ANY if each & CARRY and not each & OVERFLOW)
TAKEN, PASSED, CARRIED, KEPT = "taken", "passed", "carry", "no-carry"
OTHER, NEGATIVE_SIDE, POSITIVE_SIDE = "not-zero", "negative", "positive"
ENTRY, BYTE, ON_STACK, BYTES = "entry-", "byte-", "stack-index", "ours byte"
NOTHING = Known()
GROUPED = (ENTRY, BYTE, ABOVE, LAST, ROW, *REFINED)
MOST_PLAYED = 256
SIGN_BIT = 31
IDLE = frozenset((arm.ARM_INS_NOP,))

type Goal = tuple[str, int, str, int]
type Set = frozenset[int]


@dataclass(frozen=True)
class State:
    address: int
    last: int = 0
    flags: Set = ANY
    is_same: bool = False


@dataclass(frozen=True)
class Loose:
    low: int
    high: int
    base: int
    has_table: bool

    def goal(self, address: int) -> Goal:
        return "ours", self.base, f"{BYTE}{address - self.base}", 0


@dataclass(frozen=True)
class Walk:
    goals: frozenset[Goal]
    feeds: dict[int, frozenset[int]]
    reached: frozenset[int]


@dataclass
class Path:
    goals: set[Goal] = field(default_factory=set)
    feeds: dict[int, set[int]] = field(default_factory=dict)
    seen: set[State] = field(default_factory=set)
    todo: list[State] = field(default_factory=list)


def probe_of(raw: arm.CsInsn) -> tuple[Setter, bool] | None:
    operands = raw.operands
    if raw.id == arm.ARM_INS_CLZ:
        return Setter(raw.address, arm.ARM_INS_CMP, Operand(operands[1].reg), Operand(None), False), False
    for operand in operands:
        by = operand.shift.value if operand.type == arm.ARM_OP_REG and operand.shift.type in (arm.ARM_SFT_ASR, arm.ARM_SFT_LSR) else 0
        if by == SIGN_BIT:
            return Setter(raw.address, arm.ARM_INS_CMP, Operand(operand.reg), Operand(None), False), True
    if raw.id in (arm.ARM_INS_ASR, arm.ARM_INS_LSR) and operands[-1].type == arm.ARM_OP_IMM and operands[-1].imm == SIGN_BIT:
        return Setter(raw.address, arm.ARM_INS_CMP, Operand(operands[-2].reg), Operand(None), False), True
    return None


def _left_by(found: Instruction) -> Set:
    if found.raw.id not in DIFFERENCES - CHAINED:
        return ANY
    setter = setter_of(found)
    if setter is None or found.raw.id == arm.ARM_INS_RSB or setter.right != Operand(None):
        return APART
    return FROM_NOUGHT


class Ours:
    def __init__(self, placed: Placed, known: Known = NOTHING) -> None:
        self.known = known
        self.placed = placed
        self.instructions = {each.address: each for low, high, is_thumb in placed.code for each in self._read(low, high, is_thumb)}
        self.starts = [low for low, _, _ in placed.labels]
        end = OURS + len(placed.content)
        self.values = Values(self.instructions, Words(placed.content, OURS), placed.relocated, end, placed.objects, self.starts)
        self.probes = {address: probe for address, each in self.instructions.items() if (probe := probe_of(each.raw)) is not None}
        self.fine, self.levels = {}, frozenset()
        self.above: dict[int, Height] = {}
        self._draw()
        rough = self.walk(frozenset())
        self.values.settle({address: self._count(address, rough) for address in list(self.values.tables)})
        self._draw()
        self._refine(rough)
        self.loose = tuple(self._loose())
        for each in self.loose:
            self.values.constants |= set(range(min(each.high - each.base, MOST_PLAYED)))
        if self.values.stacked:
            self.values.constants |= set(range(MOST_PLAYED))
        self.whole = self.walk(frozenset())
        self.puzzles = self.values.puzzles | self._unfollowed()
        graph = graph_of(self.instructions)
        self.lasts = Lasts(self.instructions, graph, sorted({self.placed.start, *self.starts}), self.whole.feeds)
        self.tables = Tables(self.instructions, graph, set().union(*self.whole.feeds.values()))

    def _refine(self, rough: Walk) -> None:
        readers = by_feeder(rough.feeds)
        entries = {low: () for low in self._aimed_at() if low in self.starts} | {self.placed.start: self.known.words}
        self.flowing = Flowing(self.instructions, self.values.following, Words(self.placed.content, OURS), entries, self.known)
        self.fine, drawn = self.values.turns.fine(
            lambda at, test, limit: self._highest(at, test, limit, rough), lambda at: at in self.probes or is_on_zero(self.instructions, readers.get(at, ())),
            self._holds,
        )
        self.levels = levels_of(self.instructions, readers) - self.values.ending()
        self.values.constants |= drawn
        tables = self.values.tables.keys() | self.values.jumps.keys()
        self.above = heights_of(self.instructions, self.flowing, all_on_zero(self.instructions, readers), gathered(self.instructions, readers), tables, self.values.turns)

    def _holds(self, pick: Pick, value: int) -> bool:
        source, state = pick.source, self.flowing.states.get(pick.at)
        if state is None or not isinstance(pick.value, Linear) or not self._is_given(pick.value.origin):
            return False
        held = span_of(state.get(source.register))
        return (held if source.shift == arm.ARM_SFT_INVALID else Flowing.shifted(held, pick.at, source.register, source.shift, source.amount)).holds(value)

    def _is_given(self, origin: int) -> bool:
        address, name = origin >> 8, origin & 255
        if name < FIRST_NEW:
            return address == self.placed.start
        raw = self.instructions[address].raw
        return raw.id in CALLS or raw.id in LOADS and all(each.mem.base not in (arm.ARM_REG_SP, PC) for each in raw.operands if each.type == arm.ARM_OP_MEM)

    def _highest(self, address: int, test: int, limit: Test, rough: Walk) -> list[int]:
        sides = (False, UNDER), (True, BELOW)
        return [limit.highest(is_strict) for is_strict, each in sides if self._is_behind(address, Guard(test, 0, *each), rough)]

    @staticmethod
    def is_folded(goal: Goal) -> bool:
        return goal[2] == LEVEL or goal[2].startswith((BIT, SAME, ENTRY))

    def _draw(self) -> None:
        for address, found in self.instructions.items():
            found.edges = list(self._edges(address, found))

    def _count(self, address: int, rough: Walk) -> int:
        guards = sorted(self.values.guards[address], key=lambda guard: guard.count)
        return next((guard.count for guard in guards if self._is_behind(address, guard, rough)), self.values.ends[address])

    def _is_behind(self, address: int, guard: Guard, rough: Walk) -> bool:
        readers = [self.instructions[reader] for reader, lasts in rough.feeds.items() if guard.test in lasts]
        within = {("ours", each.address, TAKEN, guard.test) for each in readers if each.condition in guard.taken}
        within |= {("ours", each.address, PASSED, guard.test) for each in readers if each.condition in guard.passed}
        left = self.walk(frozenset(within))
        if not self.instructions[address].is_conditional:
            return address not in left.reached
        return not any(goal[1:3] == (address, TAKEN) for goal in left.goals)

    def _read(self, low: int, high: int, is_thumb: bool) -> Iterator[Instruction]:
        reader = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB if is_thumb else capstone.CS_MODE_ARM)
        reader.detail = True
        step, address = 2 if is_thumb else 4, low
        while address < high:
            raw = next(reader.disasm(self.placed.content[address - OURS : address - OURS + 4], address, 1), None)
            if raw is not None:
                yield Instruction(address, raw.size, raw.cc, raw)
            address += step if raw is None else raw.size

    def _unfollowed(self) -> set[int]:
        lost = self.instructions.keys() - self.whole.reached
        return {address for address in lost if not self._is_idle(self.instructions[address])}

    @staticmethod
    def _is_idle(found: Instruction) -> bool:
        raw = found.raw
        is_move = raw.id == arm.ARM_INS_MOV and raw.operands[0].reg == raw.operands[1].reg and raw.operands[1].type == arm.ARM_OP_REG
        return raw.id in IDLE or raw.id in STRANGE or is_move

    def _edges(self, address: int, found: Instruction) -> Iterator[Edge]:
        raw, following = found.raw, address + found.size
        if address in self.values.jumps:
            yield from ((target, True) for target in self.values.targets(address))
        elif raw.id == arm.ARM_INS_B:
            yield raw.operands[0].imm, True
            if not found.is_conditional:
                return
        elif raw.id in CALLS or raw.id != arm.ARM_INS_BX and PC not in raw.regs_access()[1]:
            yield following, True
        yield following, False

    def walk(self, excused: frozenset[Goal]) -> Walk:
        path = Path(todo=[State(self.placed.start)])
        path.todo += [State(low) for low in self.starts if low in self._aimed_at()]
        while path.todo:
            state = path.todo.pop()
            if state in path.seen or state.address not in self.instructions:
                continue
            path.seen.add(state)
            self._pass(path, state, excused)
        feeds = {reader: frozenset(lasts) for reader, lasts in path.feeds.items()}
        path.goals -= set(without_reader(path.goals, self.instructions, by_feeder(feeds), excused))
        return Walk(frozenset(path.goals), feeds, frozenset(state.address for state in path.seen))

    def _aimed_at(self) -> set[int]:
        words = Words(self.placed.content, OURS)
        return {words[at] & ~1 for at in self.placed.relocated}

    def _pass(self, path: Path, state: State, excused: frozenset[Goal]) -> None:
        address, last, flags = state.address, state.last, state.flags
        found, taken = self.instructions[address], flags
        if found.is_conditional:
            taken = frozenset(each for each in flags if holds(found.condition, each))
            passed = self._side(path, address, PASSED, last, flags - taken, excused)
            path.feeds.setdefault(address, set()).add(last)
            taken = self._side(path, address, TAKEN, last, taken, excused)
            if passed:
                path.todo.append(replace(state, address=address + found.size, flags=passed))
        if not taken:
            return
        path.goals |= {goal for goal in self._inner(found, last, taken, path) if goal not in excused}
        after = self._after(found, replace(state, flags=taken))
        if found.raw.id in CALLS and found.raw.operands[0].type == arm.ARM_OP_IMM:
            path.todo.append(State(found.raw.operands[0].imm & ~1))
        path.todo += [replace(after, address=target) for target in self._leaving(found, excused)]

    def _after(self, found: Instruction, state: State) -> State:
        if found.raw.id in CALLS:
            return State(found.address)
        if found.raw.update_flags:
            is_again = state.is_same and self._is_again(found, self.instructions[state.last])
            return State(found.address, found.address, state.flags if is_again else _left_by(found), True)
        if state.is_same and set(found.raw.regs_access()[1]) & set(self.instructions[state.last].raw.regs_access()[0]):
            return replace(state, is_same=False)
        return state

    @staticmethod
    def _is_again(found: Instruction, last: Instruction) -> bool:
        return found.raw.id == last.raw.id == arm.ARM_INS_CMP and found.raw.op_str == last.raw.op_str

    @staticmethod
    def _side(path: Path, address: int, name: str, last: int, side: Set, excused: frozenset[Goal]) -> Set:
        goal = "ours", address, name, last
        if not side or goal in excused:
            return frozenset()
        path.goals.add(goal)
        return side

    def _inner(self, found: Instruction, last: int, flags: Set, path: Path) -> Iterator[Goal]:
        address = found.address
        if found.raw.id in CHAINED:
            path.feeds.setdefault(address, set()).add(last)
            sides = {bool(each & CARRY) for each in flags}
            yield from (("ours", address, CARRIED if side else KEPT, last) for side in sides)
        if address in self.values.stacked:
            yield "ours", address, ON_STACK, 0
        if address in self.probes:
            names = (NEGATIVE_SIDE, POSITIVE_SIDE) if self.probes[address][1] else (NOUGHT, OTHER)
            yield from (("ours", address, name, 0) for name in names)
        if address in self.levels:
            yield "ours", address, LEVEL, 0
        if address in self.fine:
            yield from (("ours", address, name, 0) for name in self.fine[address].wanted.values())
        if address in self.above:
            yield from (("ours", address, name, 0) for name in self.above[address].told)
        table = self.values.tables.get(address)
        if table is not None:
            yield from (("ours", address, f"{ENTRY}{rank}", 0) for rank in range(table.count))

    def lent(self) -> frozenset[Goal]:
        rises = ((each, reach, name) for each in self.above.values() for name, reach, _ in each.names)
        lent = {("ours", each.at, name, 0) for each, reach, name in rises if reach.cut.is_lent}
        return frozenset(lent | {("ours", at, name, 0) for at, name in self.lasts.names()})

    def is_constant(self, address: int, size: int) -> bool:
        return any(low <= address and address + size <= high for low, high, _ in self.placed.objects)

    def _leaving(self, found: Instruction, excused: frozenset[Goal]) -> set[int]:
        if found.address not in self.values.jumps:
            return {target for target, side in found.edges if side}
        load, _ = self.values.jumps[found.address]
        ranks = range(self.values.tables[load].count)
        return self.values.targets(found.address, frozenset(rank for rank in ranks if ("ours", load, f"{ENTRY}{rank}", 0) in excused))

    def _loose(self) -> Iterator[Loose]:
        for low, high, _ in self.placed.objects:
            tables = [table for table in self.values.tables.values() if low <= table.first < high]
            rows = [(low + (each.first - low) // each.stride * each.stride, each.count * each.stride) for each in tables]
            at = low
            for start, end in [*sorted((start, start + size) for start, size in rows), (high, high)]:
                if at < start:
                    yield Loose(at, min(start, high), low, bool(tables))
                at = max(at, end)

    def unread(self, seen: Collection[tuple]) -> frozenset[Goal]:
        held = {each.goal(at): (BYTES, at) in seen for each in self.loose for at in range(each.low, each.high)}
        touched = {goal[1] for goal, is_read in held.items() if is_read} | {each.base for each in self.loose if each.has_table}
        return frozenset(goal for goal, is_read in held.items() if not is_read and goal[1] in touched)

    def place(self, address: int) -> str:
        named = next((each for each in self.placed.objects if each[0] <= address < max(each[1], each[0] + 1)), None)
        if named is not None:
            return f"{named[2]}+{address - named[0]:#x}"
        low, _, name = self.placed.labels[max(0, bisect.bisect_right(self.starts, address) - 1)]
        return f"{name}+{address - low:#x}"

    def told(self, goal: Goal) -> tuple[str, str]:
        _, address, outcome, last = goal
        is_shared = len(self.whole.feeds.get(address, ())) > 1 and not outcome.startswith(ENTRY) and last
        return self.place(address), f"{outcome}:{self.place(last)}" if is_shared else outcome

    def beside(self, goal: Goal, missing: Collection[Goal]) -> frozenset[Goal]:
        kind = next((each for each in GROUPED if goal[2].startswith(each)), None)
        return frozenset((goal,)) if kind is None else frozenset(each for each in missing if each[1] == goal[1] and each[2].startswith(kind))

    def behind(self, missing: Collection[Goal]) -> frozenset[Goal]:
        readers, found = by_feeder(self.whole.feeds), set()
        for goal in missing:
            sides = [side for side in sides_of(goal, self.instructions, readers) if side in self.whole.goals]
            if sides and all(side in missing for side in sides):
                found.add(goal)
        return frozenset(found)

    def told_together(self, goals: frozenset[Goal]) -> tuple[str, str]:
        first = min(goals)
        kind = next((each for each in GROUPED if first[2].startswith(each)), None)
        if kind is None:
            return self.told(first)
        return self.place(first[1]), kind + _as_ranges(sorted(int(goal[2].removeprefix(kind)) for goal in goals))

    def excused(self, lines: Iterable[tuple[str, str]]) -> dict[tuple[str, str], frozenset[Goal]]:
        known = {self.told(goal): goal for goal in self.whole.goals | self.lent()}
        found = {}
        for place, outcome in lines:
            outcomes = [outcome]
            kind = next((each for each in GROUPED if outcome.startswith(each)), None)
            if kind is not None:
                outcomes = [f"{kind}{rank}" for rank in _from_ranges(outcome.removeprefix(kind))]
            if kind == BYTE and not known.keys() & {(place, each) for each in outcomes}:
                known |= {self.told(goal): goal for each in self.loose for goal in map(each.goal, range(each.low, each.high))}
            if kind == ROW:
                known |= {self.told(goal): goal for at in self.tables.sites for each in outcomes for goal in (("ours", at, each, 0),)}
            if outcome == ON_STACK:
                known |= {(self.place(at), ON_STACK): ("ours", at, ON_STACK, 0) for at in self.values.unsure}
            if outcomes and all((place, each) in known for each in outcomes):
                found[place, outcome] = frozenset(known[place, each] for each in outcomes)
        return found


def _as_ranges(ranks: list[int]) -> str:
    runs: list[list[int]] = []
    for rank in ranks:
        if runs and runs[-1][1] == rank - 1:
            runs[-1][1] = rank
        else:
            runs.append([rank, rank])
    return ",".join(str(low) if low == high else f"{low}-{high}" for low, high in runs)


def _from_ranges(text: str) -> list[int]:
    found = []
    for run in text.split(","):
        low, _, high = run.partition("-")
        found += range(int(low), min(int(high or low), LARGEST_PROGRAM) + 1)
    return found
