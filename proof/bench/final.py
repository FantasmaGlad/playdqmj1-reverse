from __future__ import annotations

from collections.abc import Callable, Collection

from capstone import arm
from unicorn import Uc
from unicorn import arm_const as names

from bench.case import Case
from bench.flags import CARRY, MASK, holds, setter_of
from bench.flowing import NARROW
from bench.loops import FEW_TURNS, Bound, Branch, Instructions, Lasts
from bench.machine import Processor
from bench.watch import REGISTER, Closest, Gauge, Seen

TURNED = "turned"
PER_BRANCH, FAR = 64, 1 << 40


def place_of(raw: arm.CsInsn, register: Callable[[int], int]) -> tuple[int, int]:
    operand = next(each for each in raw.operands if each.type == arm.ARM_OP_MEM)
    place, by = operand.mem, operand.shift.value if operand.shift.type == arm.ARM_SFT_LSL else 0
    index = register(place.index) << by if place.index in REGISTER else 0
    base = register(place.base) if place.base in REGISTER else 0
    if place.base == arm.ARM_REG_PC:
        base &= ~3
    return base + index + (0 if raw.post_index else place.disp) & MASK, NARROW[raw.id][0]


class Final(Gauge):
    def __init__(self, processor: Processor, instructions: Instructions, lasts: Lasts, is_ours: bool, seen: Collection[Seen]) -> None:
        super().__init__(processor, 4 if any(each.size == 2 for each in instructions.values()) else 8)
        self.instructions, self.is_ours = instructions, is_ours
        self.bounds: dict[int, Bound] = {each.setter.address: each for held in lasts.bounds.values() for _, each in held}
        self.branches: dict[int, list[Branch]] = {}
        self.tests: dict[int, int | None] = {}
        self.keys: dict[int, tuple[Branch, bool]] = {}
        self.cells: dict[int, tuple[int, int]] = {}
        self.aimed: dict[int, list[tuple[int, int]]] = {}
        self.evaluated: dict[int, tuple[int, int, int]] = {}
        self.missing = missing = [each for each in lasts.branches if any(self.goal(each.at, each.name(side)) not in seen for side in (True, False))]
        self.bounds = {test: bound for test, bound in self.bounds.items() if any(each.bound.setter.address == test for each in missing)}
        for each in missing:
            self.branches.setdefault(each.at, []).append(each)
            self.keys |= {each.at * PER_BRANCH + 2 * each.rank + (not side): (each, side) for side in (True, False)}
        self.loads = {load for each in missing for load in each.loads}
        self.setters = {each.test: setter_of(instructions[each.test]) for each in missing}
        self.is_armed = False
        for address in sorted(self.bounds.keys() | self.branches.keys()):
            self._hook(self._on, address)

    def arm(self) -> None:
        if not self.is_armed:
            self.is_armed = True
            for address in sorted((self.loads | self.setters.keys()) - self.bounds.keys() - self.branches.keys()):
                self._hook(self._on, address)

    def begin(self, case: Case) -> None:
        super().begin(case)
        self.cells, self.aimed, self.evaluated, self.tests = {}, {}, {}, {}

    def has_less(self, seen: Collection[Seen]) -> bool:
        return any(all(self.goal(each.at, each.name(side)) in seen for side in (True, False)) for each in self.missing)

    def goal(self, address: int, name: str) -> Seen:
        return ("ours", address, name, 0) if self.is_ours else ("above", address, name)

    def _on(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        flags = uc.reg_read(names.UC_ARM_REG_CPSR)
        for branch in self.branches.get(address, ()):
            self._judge(branch, holds(branch.condition, flags))
        found = self.instructions[address]
        if found.is_conditional and not holds(found.condition, flags):
            return
        if address in self.loads:
            self.cells[address] = place_of(found.raw, self.register)
        if address in self.setters:
            setter = self.setters[address]
            self.tests[address] = None if setter is None else setter.distance(self.register, flags & CARRY)
        if address in self.bounds:
            self._turn(self.bounds[address])

    def _turn(self, bound: Bound) -> None:
        test, counter, limit = bound.setter.address, self.register(bound.counter), bound.limit.of(self.register)
        before = self.evaluated.get(test)
        count = before[2] + 1 if before is not None and before[0] + bound.by & MASK == counter else 1
        self.evaluated[test] = counter, limit, count
        if bound.ends(counter, limit):
            self.now.add((TURNED, self.is_ours, test, min(count, FEW_TURNS + 1)))

    def _judge(self, branch: Branch, side: bool) -> None:
        bound = branch.bound
        before = self.evaluated.get(bound.setter.address)
        if not bound.is_fixed and before is None:
            return
        limit = bound.limit.of(self.register) if bound.is_fixed else before[1]
        if not bound.ends(self.register(bound.counter) + branch.ahead, limit):
            return
        self.now.add(self.goal(branch.at, branch.name(side)))
        if self.case is not None:
            self.closest.setdefault(branch.at * PER_BRANCH + 2 * branch.rank + side, Closest(FAR, 0, self.case))
        distance, first = self.tests.get(branch.test), branch.at * PER_BRANCH + 2 * branch.rank
        if distance is not None:
            for key in (first, first + 1):
                self.note(key, distance)
                self.aimed[key] = [self.cells[load] for load in branch.loads if load in self.cells]
