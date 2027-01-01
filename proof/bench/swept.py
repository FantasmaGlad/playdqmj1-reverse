from __future__ import annotations

from typing import TYPE_CHECKING

from unicorn import Uc
from unicorn import arm_const as names

from bench.aim import Aim, Knob, Theirs
from bench.case import Case
from bench.final import place_of
from bench.flags import holds
from bench.machine import WORD
from bench.turns import BITS
from bench.watch import Gauge

if TYPE_CHECKING:
    from bench.search import Search
    from bench.subject import Subject

MOST_SWEPT = 2048
AHEAD = 8

type Entry = tuple[int, int]
type Shown = tuple[Entry, int]


class Amounts(Gauge):
    def __init__(self, subject: Subject) -> None:
        super().__init__(subject.ours, AHEAD)
        self.instructions, self.sites = subject.mine.instructions, subject.mine.values.turns.rows
        self.loaded: dict[int, int] = {}
        self.shown: set[Shown] = set()
        for address in sorted({*self.sites, *(load for load, _ in self.sites.values())}):
            self._hook(self._on, address)

    def _on(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        found = self.instructions[address]
        if found.is_conditional and not holds(found.condition, uc.reg_read(names.UC_ARM_REG_CPSR)):
            return
        if address not in self.sites:
            self.loaded[address] = place_of(found.raw, self.register)[0]
            return
        load, by = self.sites[address]
        if load in self.loaded:
            self.shown.add(((address, self.loaded[load]), self.register(by) & WORD))


class Sweep:
    def __init__(self, search: Search) -> None:
        self.search, self.subject = search, search.subject
        self.amounts: Amounts | None = None
        self.left = MOST_SWEPT
        self.seen: set[Shown] = set()

    @property
    def is_over(self) -> bool:
        return bool(self.search.found.differences) or self.search.is_late or self.left <= 0

    def run(self) -> None:
        if not self.subject.mine.values.turns.rows:
            return
        starts: dict[Entry, tuple[int, Case]] = {}
        for kept in [each for each in self.search.found.pool if not each.is_guide]:
            if self.is_over:
                return
            for entry, amount in self._played(kept.case):
                starts.setdefault(entry, (amount, kept.case))
        for entry, (amount, case) in sorted(starts.items(), key=lambda each: each[0]):
            knob = self._knob(entry, amount, case)
            if knob is not None:
                self._turn(entry, knob, case)

    def _watch(self) -> set[Shown]:
        self.subject.refresh()
        if self.amounts is None or self.amounts.processor is not self.subject.ours:
            self.subject.renew()
            self.amounts = Amounts(self.subject)
        self.amounts.shown = set()
        self.left -= 1
        return self.amounts.shown

    def _played(self, case: Case) -> set[Shown]:
        shown = self._watch()
        verdict = self.subject.compare(case)
        return set() if verdict.discarded else set(shown)

    def _knob(self, entry: Entry, amount: int, case: Case) -> Knob | None:
        self._played(case)
        for knob, value in list(Aim(self.search, Theirs(self.subject)).knobs(case)):
            if value & WORD != amount:
                continue
            for other in {amount ^ 1, max(amount - 1, 0)} - {amount}:
                turned = knob.turned(case, other)
                if self.is_over:
                    return None
                if turned is not None and (entry, other) in self._played(turned):
                    return knob
        return None

    def _turn(self, entry: Entry, knob: Knob, case: Case) -> None:
        for amount in range(BITS):
            turned = knob.turned(case, amount)
            if turned is None or (entry, amount) in self.seen:
                continue
            if self.is_over:
                return
            shown = self._watch()
            if not self.search.judge(turned).discarded:
                self.seen |= shown
