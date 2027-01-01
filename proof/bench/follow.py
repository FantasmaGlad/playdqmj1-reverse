from __future__ import annotations

from dataclasses import dataclass

from capstone import arm
from unicorn import Uc
from unicorn import arm_const as names

from bench.case import Case
from bench.decode import Instruction
from bench.flags import CARRY, CHAINED, Setter, holds, setter_of, signed
from bench.deeper import Deeper
from bench.held import Table
from bench.levels import LEVEL
from bench.machine import Processor
from bench.ours import CARRIED, ENTRY, KEPT, NEGATIVE_SIDE, NOUGHT, OTHER, PASSED, POSITIVE_SIDE, TAKEN, Goal, Ours
from bench.turns import Fine
from bench.watch import REGISTER, Coverage, Gauge


@dataclass(frozen=True)
class Step:
    found: Instruction
    setter: Setter | None
    probe: tuple[Setter, bool] | None
    table: Table | None
    fine: Fine | None
    is_level: bool


class Follow(Gauge):
    def __init__(self, processor: Processor, ours: Ours, missing: frozenset[Goal], excused: frozenset[Goal]) -> None:
        super().__init__(processor, 8)
        self.ours, self.missing = ours, missing
        self.steps: dict[int, Step] = {}
        self.aims: dict[int, set[Goal]] = {}
        self.entries: dict[int, dict[int, Goal]] = {}
        self.held: dict[int, int] = {}
        self.sources = {each.pick.pick.at: each for each in ours.fine.values() if each.pick is not None}
        self.deeper = Deeper(processor, ours.values.unsure if ours.values.has_frame else ())
        for goal in missing | excused & ours.whole.goals:
            self._add(goal[1])
            for feeder in ours.whole.feeds.get(goal[1], ()):
                self._add_setter(feeder)
        for goal in missing:
            _, address, outcome, last = goal
            if address in ours.probes and outcome in (NOUGHT, OTHER, NEGATIVE_SIDE, POSITIVE_SIDE):
                self.aims.setdefault(address, set()).add(goal)
            fine = ours.fine.get(address)
            if outcome.startswith(ENTRY):
                self.entries.setdefault(address, {})[int(outcome.removeprefix(ENTRY))] = goal
            elif fine is not None and outcome in fine.wanted.values():
                self._add(address if fine.pick is None else fine.pick.pick.at)
                self.entries.setdefault(-address, {}).update((value, goal) for value, name in fine.wanted.items() if name == outcome)
            elif outcome == LEVEL:
                self.aims.setdefault(address, set()).add(goal)
            elif last:
                self.aims.setdefault(last, set()).add(goal)

    def _add(self, address: int) -> None:
        if address in self.steps:
            return
        found = self.ours.instructions[address]
        ours = self.ours
        self.steps[address] = Step(
            found, setter_of(found), ours.probes.get(address), ours.values.tables.get(address), ours.fine.get(address), address in ours.levels
        )
        self._hook(self._on_step, address)

    def _add_setter(self, address: int) -> None:
        if not address or address in self.steps:
            return
        self._add(address)
        if self.ours.instructions[address].raw.id in CHAINED:
            for feeder in self.ours.whole.feeds.get(address, ()):
                self._add_setter(feeder)

    def begin(self, case: Case) -> None:
        super().begin(case)
        self.deeper.first.clear()
        self.held.clear()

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
        if address in self.sources:
            self.held[address] = self.sources[address].value(self.register)
        if step.fine is not None:
            self._refine(address, step.fine)
        if found.raw.update_flags:
            self.last = address
            if step.setter is not None:
                if not self.measure(step.setter, flags) and step.is_level:
                    self.now.add(("ours", address, LEVEL, 0))
            elif found.raw.id == arm.ARM_INS_MOV and found.raw.operands[1].reg in REGISTER:
                self.note_null(self.register(found.raw.operands[1].reg))

    def _refine(self, address: int, fine: Fine) -> None:
        value = fine.value(self.register) if fine.pick is None else self.held.get(fine.pick.pick.at)
        if value is not None:
            self.now.add(("ours", address, fine.told(value), 0))
            self.note(-address, value)

    def _rank(self, found: Instruction, table: Table) -> int:
        place = next(each for each in found.raw.operands if each.type == arm.ARM_OP_MEM)
        index = self.register(place.mem.index) if place.mem.index else 0
        at = self.register(place.mem.base) + (index << place.shift.value if place.shift.type == arm.ARM_SFT_LSL else index)
        return signed(at + place.mem.disp - table.first & 0xFFFFFFFF) // table.stride

    def is_met(self, address: int, wanted: int, coverage: Coverage) -> bool:
        if address in self.entries:
            return wanted not in self.entries[address] or self.entries[address][wanted] in coverage.seen
        return self.aims.get(address, set()) <= coverage.seen
