from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass

from capstone import arm

from bench.decode import CALLS, Instruction
from bench.flags import CARRY, DIFFERENCES, MASK, NEGATIVE, OPPOSITE, OVERFLOW, REVERSED, ZERO, Operand, Setter, holds, setter_of
from bench.flowing import LOST, NARROW

LAST = "last-"
FEW_TURNS = 8
FARTHEST_LOAD = 12

type Graph = Mapping[int, tuple[int, ...]]
type Instructions = Mapping[int, Instruction]


@dataclass(frozen=True)
class Loop:
    header: int
    body: frozenset[int]


@dataclass(frozen=True)
class Bound:
    setter: Setter
    condition: int
    is_out: bool
    counter: int
    is_left: bool
    by: int
    update: int
    is_fixed: bool

    @property
    def limit(self) -> Operand:
        return self.setter.right if self.is_left else self.setter.left

    def ends(self, counter: int, limit: int) -> bool:
        left, right = (counter, limit) if self.is_left else (limit, counter)
        return holds(self.condition, flags_after(self.setter.operation, left & MASK, right & MASK)) == self.is_out


@dataclass(frozen=True)
class Branch:
    at: int
    test: int
    condition: int
    loads: tuple[int, ...]
    ahead: int
    bound: Bound
    rank: int

    def name(self, side: bool) -> str:
        return f"{LAST}{2 * self.rank + (not side)}"


def flags_after(operation: int, left: int, right: int) -> int:
    if operation in REVERSED:
        left, right = right, left
    is_difference = operation in DIFFERENCES
    whole = left + (right ^ MASK) + 1 if is_difference else left + right
    value, other = whole & MASK, right ^ MASK if is_difference else right
    is_over = (left ^ value) & (other ^ value) & NEGATIVE
    return value & NEGATIVE | (0 if value else ZERO) | (CARRY if whole > MASK else 0) | (OVERFLOW if is_over else 0)


def graph_of(instructions: Instructions) -> Graph:
    return {at: tuple(dict.fromkeys(target for target, _ in found.edges if target in instructions)) for at, found in instructions.items()}


def _returns(graph: Graph, starts: Iterable[int]) -> set[tuple[int, int]]:
    found, done, open_ones = set(), set(), set()
    for start in starts:
        todo = [(start, iter(graph.get(start, ())))] if start not in done else []
        done.add(start)
        open_ones.add(start)
        while todo:
            at, left = todo[-1]
            after = next(left, None)
            if after is None:
                todo.pop()
                open_ones.discard(at)
            elif after in open_ones:
                found.add((at, after))
            elif after not in done:
                done.add(after)
                open_ones.add(after)
                todo.append((after, iter(graph[after])))
    return found


def loops_of(graph: Graph, before: Mapping[int, Collection[int]], starts: Iterable[int]) -> list[Loop]:
    bodies: dict[int, set[int]] = {}
    for last, header in _returns(graph, starts):
        body, todo = bodies.setdefault(header, {header}), [last]
        while todo:
            at = todo.pop()
            if at not in body:
                body.add(at)
                todo += before.get(at, ())
    return sorted((Loop(header, frozenset(body)) for header, body in bodies.items()), key=lambda each: (len(each.body), each.header))


def _writes(found: Instruction) -> set[int]:
    return set(found.raw.regs_access()[1]) | (set(LOST) if found.raw.id in CALLS else set())


def _moved_by(found: Instruction, register: int) -> int | None:
    raw = found.raw
    if found.is_conditional:
        return None
    if raw.id in (arm.ARM_INS_ADD, arm.ARM_INS_SUB) and raw.operands[-1].type == arm.ARM_OP_IMM and raw.operands[-2].reg == register:
        return raw.operands[-1].imm if raw.id == arm.ARM_INS_ADD else -raw.operands[-1].imm
    places = [each.mem for each in raw.operands if each.type == arm.ARM_OP_MEM]
    if not raw.writeback or not places or places[0].base != register or places[0].index or raw.operands[0].reg == register:
        return None
    if not raw.post_index:
        return places[0].disp
    return raw.operands[-1].imm if raw.operands[-1].type == arm.ARM_OP_IMM else places[0].disp or None


class Lasts:
    def __init__(self, instructions: Instructions, graph: Graph, starts: Iterable[int], feeds: Mapping[int, Collection[int]]) -> None:
        self.instructions, self.graph, self.feeds = instructions, graph, feeds
        self.before: dict[int, set[int]] = {}
        for at, targets in graph.items():
            for each in targets:
                self.before.setdefault(each, set()).add(at)
        self.loops = loops_of(graph, self.before, starts)
        self.writes = {at: _writes(instructions[at]) for loop in self.loops for at in loop.body}
        self.bounds = {loop.header: tuple(self._bounds(loop)) for loop in self.loops}
        self.readers = {reader for loop in self.loops for reader, _ in self.bounds[loop.header]}
        self.branches: list[Branch] = []
        ranks: dict[int, int] = {}
        for loop in self.loops:
            for branch in self._branches(loop):
                rank = ranks[branch.at] = ranks.get(branch.at, -1) + 1
                self.branches.append(Branch(branch.at, branch.test, branch.condition, branch.loads, branch.ahead, branch.bound, rank))

    def names(self) -> frozenset[tuple[int, str]]:
        return frozenset((each.at, each.name(side)) for each in self.branches for side in (True, False))

    def owed(self, turns: Iterable[tuple[int, int]]) -> frozenset[tuple[int, str]]:
        counts: dict[int, set[int]] = {}
        for test, count in turns:
            counts.setdefault(test, set()).add(count)
        due = {test for test, held in counts.items() if len(held) > 1 or max(held) > FEW_TURNS}
        return frozenset((each.at, each.name(side)) for each in self.branches if each.bound.setter.address in due for side in (True, False))

    def _bounds(self, loop: Loop) -> Iterator[tuple[int, Bound]]:
        for reader in sorted(loop.body):
            targets, tests = self.graph[reader], self.feeds.get(reader, ())
            outside = [each for each in targets if each not in loop.body]
            if not self.instructions[reader].is_conditional or len(targets) != 2 or len(outside) != 1 or len(tests) != 1:
                continue
            test = next(iter(tests))
            setter = setter_of(self.instructions[test]) if test in loop.body else None
            if setter is None or setter.is_chained or self.instructions[test].is_conditional:
                continue
            is_out = outside[0] != reader + self.instructions[reader].size
            yield from ((reader, bound) for bound in self._counted(loop, setter, self.instructions[reader].condition, is_out))

    def _counted(self, loop: Loop, setter: Setter, condition: int, is_out: bool) -> Iterator[Bound]:
        for is_left, counter, limit in ((True, setter.left, setter.right), (False, setter.right, setter.left)):
            if counter.register is None or counter != Operand(counter.register):
                continue
            writers = [at for at in loop.body if counter.register in self.writes[at]]
            by = _moved_by(self.instructions[writers[0]], counter.register) if len(writers) == 1 else None
            if by:
                is_fixed = limit.register is None or not any(limit.register in self.writes[at] for at in loop.body)
                yield Bound(setter, condition, is_out, counter.register, is_left, by, writers[0], is_fixed)
                return

    def _branches(self, loop: Loop) -> Iterator[Branch]:
        bounds = [bound for _, bound in self.bounds[loop.header]]
        if len(bounds) != 1:
            return
        met = set()
        for at in sorted(loop.body - self.readers):
            tests, condition = self.feeds.get(at, ()), self.instructions[at].condition
            if not self.instructions[at].is_conditional or len(tests) != 1:
                continue
            test, ahead = next(iter(tests)), self._ahead(loop, at, bounds[0])
            key = test, OPPOSITE.get(condition, condition)
            if test in loop.body and key not in met and ahead is not None and self._varies(loop, test, bounds[0].counter):
                met.add(key)
                yield Branch(at, test, condition, tuple(loads_into(self.instructions, self.before, test)), ahead, bounds[0], 0)

    def _varies(self, loop: Loop, test: int, counter: int) -> bool:
        reads = set(self.instructions[test].raw.regs_access()[0]) - {counter, arm.ARM_REG_CPSR}
        return any(register in self.writes[at] for register in reads for at in loop.body)

    def _reaches(self, loop: Loop, start: int, aim: int, without: int) -> bool:
        seen, todo = set(), [each for each in self.graph[start] if each in loop.body]
        while todo:
            at = todo.pop()
            if at == aim:
                return True
            if at != without and at not in seen:
                seen.add(at)
                todo += [each for each in self.graph[at] if each in loop.body]
        return False

    def _ahead(self, loop: Loop, at: int, bound: Bound) -> int | None:
        test = bound.setter.address
        if bound.update == test:
            return 0
        is_before, is_after = self._reaches(loop, at, test, bound.update), self._reaches(loop, at, bound.update, test)
        if is_before == is_after:
            return None
        return bound.by if is_after else 0


def loads_into(instructions: Instructions, before: Mapping[int, Collection[int]], test: int) -> Iterator[int]:
    wanted, at = set(instructions[test].raw.regs_access()[0]), test
    for _ in range(FARTHEST_LOAD):
        at = next(iter(before.get(at, ()))) if len(before.get(at, ())) == 1 else 0
        if not at:
            return
        written = _writes(instructions[at]) & wanted
        if written and instructions[at].raw.id in NARROW:
            yield at
            wanted -= written
        elif written:
            wanted = wanted - written | set(instructions[at].raw.regs_access()[0])
