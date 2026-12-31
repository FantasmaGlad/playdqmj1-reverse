from __future__ import annotations

from dataclasses import dataclass

from capstone import arm
from unicorn import Uc
from unicorn import arm_const as names

from bench.decode import Instruction
from bench.flags import CARRY, CHAINED, Setter, holds, setter_of, signed
from bench.held import Table
from bench.machine import Processor
from bench.ours import CARRIED, ENTRY, KEPT, NEGATIVE_SIDE, NOUGHT, OTHER, PASSED, POSITIVE_SIDE, TAKEN, Goal, Ours
from bench.watch import REGISTER, Coverage, Gauge


@dataclass(frozen=True)
class Step:
    found: Instruction
    setter: Setter | None
    probe: tuple[Setter, bool] | None
    table: Table | None


class Follow(Gauge):
    def __init__(self, processor: Processor, ours: Ours, missing: frozenset[Goal], excused: frozenset[Goal]) -> None:
        super().__init__(processor, 8)
        self.ours, self.missing = ours, missing
        self.steps: dict[int, Step] = {}
        self.aims: dict[int, set[Goal]] = {}
        self.entries: dict[int, set[int]] = {}
        for goal in missing | excused & ours.whole.goals:
            self._add(goal[1])
            for feeder in ours.whole.feeds.get(goal[1], ()):
                self._add_setter(feeder)
        for goal in missing:
            _, address, outcome, last = goal
            if address in ours.probes and outcome in (NOUGHT, OTHER, NEGATIVE_SIDE, POSITIVE_SIDE):
                self.aims.setdefault(address, set()).add(goal)
            if outcome.startswith(ENTRY):
                self.entries.setdefault(address, set()).add(int(outcome.removeprefix(ENTRY)))
            elif last:
                self.aims.setdefault(last, set()).add(goal)

    def _add(self, address: int) -> None:
        if address in self.steps:
            return
        found = self.ours.instructions[address]
        self.steps[address] = Step(found, setter_of(found), self.ours.probes.get(address), self.ours.values.tables.get(address))
        self._hook(self._on_step, address)

    def _add_setter(self, address: int) -> None:
        if not address or address in self.steps:
            return
        self._add(address)
        if self.ours.instructions[address].raw.id in CHAINED:
            for feeder in self.ours.whole.feeds.get(address, ()):
                self._add_setter(feeder)

    def _on_step(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        step, flags = self.steps[address], uc.reg_read(names.UC_ARM_REG_CPSR)
        found = step.found
        if found.is_conditional:
            side = holds(found.condition, flags)
            self.now.add(("ours", address, TAKEN if side else PASSED, self.last))
            if not side:
                return
        if found.raw.id in CHAINED:
            self.now.add(("ours", address, CARRIED if flags & CARRY else KEPT, self.last))
        if step.probe is not None:
            setter, is_sign = step.probe
            distance = self.measure(setter, flags)
            name = (NEGATIVE_SIDE if distance < 0 else POSITIVE_SIDE) if is_sign else OTHER if distance else NOUGHT
            self.now.add(("ours", address, name, 0))
        if step.table is not None:
            rank = self._rank(found, step.table)
            self.now.add(("ours", address, f"{ENTRY}{rank}", 0))
            self.note(address, rank)
        if found.raw.update_flags:
            self.last = address
            if step.setter is not None:
                self.measure(step.setter, flags)
            elif found.raw.id == arm.ARM_INS_MOV and found.raw.operands[1].reg in REGISTER:
                self.note_null(self.register(found.raw.operands[1].reg))

    def _rank(self, found: Instruction, table: Table) -> int:
        place = next(each for each in found.raw.operands if each.type == arm.ARM_OP_MEM)
        index = self.register(place.mem.index) if place.mem.index else 0
        at = self.register(place.mem.base) + (index << place.shift.value if place.shift.type == arm.ARM_SFT_LSL else index)
        return signed(at + place.mem.disp - table.first & 0xFFFFFFFF) // table.stride

    def is_met(self, address: int, wanted: int, coverage: Coverage) -> bool:
        if address in self.entries:
            return ("ours", address, f"{ENTRY}{wanted}", 0) in coverage.seen
        return self.aims[address] <= coverage.seen
