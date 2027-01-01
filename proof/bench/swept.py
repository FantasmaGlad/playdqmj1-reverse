from __future__ import annotations

from collections.abc import Collection, Iterable, Iterator
from typing import TYPE_CHECKING

from unicorn import Uc
from unicorn import arm_const as names

from bench.aim import Aim, Knob, Theirs
from bench.bounds import UNSWEPT
from bench.case import Case
from bench.final import place_of
from bench.flags import holds
from bench.machine import WORD
from bench.turns import BITS
from bench.watch import Gauge

if TYPE_CHECKING:
    from bench.judge import Report
    from bench.ours import Ours
    from bench.search import Findings, Search
    from bench.subject import Subject

MOST_SWEPT = 2048
AHEAD = 8
ANY_ENTRY = 0
MOST_TOLD = 12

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
        self.sites = self.subject.mine.values.turns.rows
        self.amounts: Amounts | None = None
        self.left = MOST_SWEPT
        self.first: dict[Entry, tuple[int, Case]] = {}
        self.cases: dict[Shown, Case] = {}
        self.seen: set[Shown] = set()
        self.compared: set[Shown] = set()
        self.is_stopped = False

    @property
    def is_over(self) -> bool:
        return bool(self.search.found.differences) or self.search.is_late or self.left <= 0

    def _stops(self) -> bool:
        self.is_stopped = self.is_stopped or self.is_over
        return self.is_stopped

    def run(self) -> None:
        found = self.search.found
        if not self.sites or found.differences:
            return
        starts = self.first | self._survey()
        known = set() if self.is_stopped else {site for site, _ in starts}
        left = {(site, ANY_ENTRY) for site in self.sites.keys() - known}
        for entry in sorted(starts):
            if not self._is_swept(entry, *starts[entry]):
                left.add(entry)
        left |= {entry for entry in starts if self._is_kept_back(entry)}
        swept = {entry for entry in starts.keys() - left if self._is_whole(entry)}
        if not found.differences:
            found.unswept, found.swept = left, swept

    def _survey(self) -> dict[Entry, tuple[int, Case]]:
        starts: dict[Entry, tuple[int, Case]] = {}
        for kept in [each for each in self.search.found.pool if not each.is_guide]:
            if self._stops():
                break
            for entry, amount in self._played(kept.case):
                starts.setdefault(entry, (amount, kept.case))
        return starts

    def watch(self) -> None:
        if not self.sites:
            return
        self.subject.refresh()
        if self.amounts is None or self.amounts.processor is not self.subject.ours:
            self.subject.renew()
            self.amounts = Amounts(self.subject)
        self.amounts.shown = set()

    def note(self, case: Case) -> None:
        if self.amounts is not None:
            self.compared |= self.amounts.shown
            for entry, amount in self.amounts.shown:
                self.first.setdefault(entry, (amount, case))
                self.cases.setdefault((entry, amount), case)

    def _played(self, case: Case) -> set[Shown]:
        self.watch()
        self.left -= 1
        verdict = self.subject.compare(case)
        return set() if verdict.discarded or self.amounts is None else set(self.amounts.shown)

    def _is_swept(self, entry: Entry, amount: int, case: Case) -> bool:
        knob = None if self._stops() else self._knob(entry, amount, case)
        if knob is not None and self._turn(entry, knob, case) and self._turns_the_others(entry):
            return True
        return self._is_whole(entry)

    def _is_whole(self, entry: Entry) -> bool:
        return all((entry, rank) in self.compared for rank in range(BITS))

    def _turns_the_others(self, entry: Entry) -> bool:
        for amount in range(BITS):
            case = self.cases.get((entry, amount))
            if case is None or (entry, amount) in self.seen:
                continue
            knob = self._knob(entry, amount, case)
            if knob is None or not self._turn(entry, knob, case):
                return False
        return True

    def _is_kept_back(self, entry: Entry) -> bool:
        own = {amount for each, amount in self.compared if each == entry}
        return any(each[0] == entry[0] and amount < BITS and amount not in own for each, amount in self.compared)

    def _knob(self, entry: Entry, amount: int, case: Case) -> Knob | None:
        self._played(case)
        for knob, value in list(Aim(self.search, Theirs(self.subject)).knobs(case)):
            if value & WORD != amount:
                continue
            for other in {amount ^ 1, max(amount - 1, 0)} - {amount}:
                turned = knob.turned(case, other)
                if self._stops():
                    return None
                if turned is not None and (entry, other) in self._played(turned):
                    return knob
        return None

    def _turn(self, entry: Entry, knob: Knob, case: Case) -> bool:
        lost = set()
        for amount in range(BITS):
            turned = knob.turned(case, amount)
            if turned is None or (entry, amount) in self.seen:
                continue
            if self._stops():
                return False
            self.left -= 1
            if self.search.judge(turned).discarded:
                lost.add((entry, amount))
            elif self.amounts is not None:
                self.seen |= self.amounts.shown
        return lost <= self.compared


def left_by(findings: Collection[Findings]) -> set[Entry]:
    left = set().union(*(found.unswept for found in findings)) - set().union(*(found.swept for found in findings))
    unknown = {site for site, entry in left if entry == ANY_ENTRY and all((site, entry) in found.unswept for found in findings)}
    return {(site, ANY_ENTRY) for site in unknown} | {each for each in left if each[1] != ANY_ENTRY and each[0] not in unknown}


def name_unswept(report: Report, left: Iterable[Entry], mine: Ours) -> None:
    entries = sorted(left)
    report.unswept = [f"{mine.place(site)} reads {'any entry' if entry == ANY_ENTRY else mine.place(entry)}" for site, entry in entries]
    if entries:
        report.counts[UNSWEPT] = len(entries)


def _entries_at(mine: Ours, site: int) -> Iterator[int]:
    table = mine.values.tables.get(mine.values.turns.rows[site][0])
    if table is not None:
        ends = (high for low, high, _ in mine.placed.objects if low <= table.first < high)
        yield from range(table.first, next(ends, table.first + table.count * table.stride), table.stride)


def _refusal(mine: Ours, sites: list[int], entry: str, known: Iterable[Entry]) -> str:
    if len(sites) != 1:
        return "and several shifts have this name" if sites else "and there is no such shift"
    entries = {*_entries_at(mine, sites[0]), *(at for site, at in known if site == sites[0] and at != ANY_ENTRY)}
    return "and there is no such entry" if entry and entry not in map(mine.place, entries) else ""


def told_unswept(subject: Subject, is_simulated: bool, findings: Collection[Findings]) -> list[str]:
    mine, given, left = subject.mine, f"ours {subject.name}", left_by(findings)
    known = left.union(*(found.swept for found in findings))
    reasons, excused = [], set()
    for mark, place, outcome in sorted(subject.bench.bounds.unswept.get(subject.name, ())):
        told, entry = f"{given} {mark} {place} {outcome} is justified", outcome.partition(":")[2]
        sites = [site for site in mine.values.turns.rows if mine.place(site) == place]
        refusal = f"for another object, this one is {subject.mark}" if mark != subject.mark else _refusal(mine, sites, entry, known)
        covered = {each for each in left if each[0] in sites and (not entry or each[1] != ANY_ENTRY and mine.place(each[1]) == entry)}
        if not refusal and is_simulated and not covered and (sites[0], ANY_ENTRY) not in left:
            refusal = "and simulated leaves nothing there"
        if refusal:
            reasons.append(f"{told} {refusal}")
        else:
            excused |= covered
    missing = sorted(left - excused)
    for site, entry in missing[:MOST_TOLD]:
        suffix = "" if entry == ANY_ENTRY else f":{mine.place(entry)}"
        reasons.append(f"never swept in ours: {site:#010x}, {given} {subject.mark} {mine.place(site)} {UNSWEPT}{suffix}")
    return reasons + ([f"never swept in ours: {len(missing) - MOST_TOLD} more"] if len(missing) > MOST_TOLD else [])
