from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import replace

from capstone import arm

from bench.decode import Code, Impossible, Instruction
from bench.flags import CHAINED, WHEN_EQUAL, Flags, holds, setter_of
from bench.program import OURS
from bench.turns import BY_REGISTER, KINDS, PICKED, SAME, Fine, Test
from bench.values import BELOW, UNDER, Values

LEVEL, TAKEN, PASSED = "equal", "taken", "passed"
ON_ZERO = frozenset((arm.ARM_CC_EQ, arm.ARM_CC_NE))

type Goal = tuple[str, int, str, int]
type Readers = Mapping[int, Collection[int]]


def by_feeder(feeds: Readers) -> dict[int, set[int]]:
    found: dict[int, set[int]] = {}
    for reader, lasts in feeds.items():
        for last in lasts:
            found.setdefault(last, set()).add(reader)
    return found


def is_on_zero(instructions: Mapping[int, Instruction], readers: Iterable[int]) -> bool:
    return any(instructions[each].condition in ON_ZERO or instructions[each].raw.id in CHAINED for each in readers)


def levels_of(instructions: Mapping[int, Instruction], readers: Readers) -> frozenset[int]:
    return frozenset(
        at for at, each in readers.items() if at and instructions[at].raw.id not in CHAINED and setter_of(instructions[at]) is not None
        and any(instructions[reader].is_conditional and instructions[reader].condition not in ON_ZERO for reader in each)
    )


def without_reader(goals: Collection[Goal], instructions: Mapping[int, Instruction], readers: Readers, excused: Collection[Goal]) -> Iterator[Goal]:
    for goal in goals:
        _, address, outcome, _ = goal
        if outcome != LEVEL and not outcome.startswith((PICKED, SAME)):
            continue
        flags = 0 if outcome.startswith(PICKED) else WHEN_EQUAL
        sides = [
            ("ours", each, TAKEN if holds(instructions[each].condition, flags) else PASSED, address)
            for each in readers.get(address, ()) if instructions[each].is_conditional
        ]
        if any(side in excused for side in sides) or sides and not any(side in goals for side in sides):
            yield goal


class OfTheOriginal(Values):
    def _following(self, found: Instruction) -> Iterator[int]:
        yield from (target for target, _ in found.edges)


def fine_of(code: Code, flags: Flags, infeasible: frozenset[Impossible]) -> dict[int, Fine]:
    if not any(_turns(found) for found in code.instructions.values()):
        return {}
    values = OfTheOriginal(code.instructions, code.literals, frozenset(), OURS, (), (code.function.address,))

    def admitted(at: int, test: int, limit: Test) -> list[int]:
        found = []
        for is_strict, (taken, passed) in ((False, UNDER), (True, BELOW)):
            lost = {(each, TAKEN) for each in flags.feeds.get(test, ()) if code.instructions[each].condition in taken}
            lost |= {(each, PASSED) for each in flags.feeds.get(test, ()) if code.instructions[each].condition in passed}
            is_taken = code.instructions[at].is_conditional and not (at, TAKEN) in lost
            if lost and not is_taken and at not in code.reachable(infeasible | lost) or (at, TAKEN) in lost:
                found.append(limit.highest(is_strict))
        return found

    found, _ = values.turns.fine(admitted, lambda _: False)
    kept = {at: {rank: name for rank, name in fine.wanted.items() if (at, name) not in infeasible} for at, fine in found.items()}
    return {at: replace(fine, wanted=kept[at]) for at, fine in found.items()}


def _turns(found: Instruction) -> bool:
    raw = found.raw
    is_by_register = raw.id in KINDS and raw.operands[-1].type == arm.ARM_OP_REG and len(raw.operands) > 1
    return is_by_register or any(each.shift.type > BY_REGISTER for each in raw.operands if each.type == arm.ARM_OP_REG)

