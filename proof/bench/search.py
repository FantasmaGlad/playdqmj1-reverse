from __future__ import annotations

import random
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from bench.aim import Aim, sides_of
from bench.broken import Broken
from bench.case import ENDLESS, Call, Case, Verdict
from bench.formats import planted_at
from bench.inputs import Inputs
from bench.machine import LOOSE
from bench.received import Received
from bench.storm import CASE_WORK, WORK_PER_SECOND, Reach, stormy
from bench.subject import EVERY, Subject
from bench.swept import Sweep
from bench.united import United, ratable_in

MOST_DIFFERENCES, FURTHER = 3, 8
TRIES_PER_CASE = 50
WALKING, UNITED = 0.4, 0.2
LIGHT, HEAVY = 12, 1_000
OFTEN, RARELY = 0.1, 0.01
PLANTING = 0.1
MOST_CELLS = 1_000
UNSTABLE, CUT_SHORT = "unstable", "compared in part"
AIMED_AT = (0.25, 0.6, 0.95)
LIGHTENED_AT = (50, 400, 2_000)
ALL_WORK, ALL_CASES = "work", "cases"


@dataclass(frozen=True)
class Budget:
    cases: int
    seconds: float = 0.0
    work: int = 0
    most: int = 0
    enough: int = 0

    @property
    def allowed(self) -> int:
        return self.work or round(self.seconds * WORK_PER_SECOND)

    @property
    def furthest(self) -> int:
        return self.allowed * (FURTHER if self.enough else 1)


@dataclass
class Kept:
    case: Case
    cells: list[tuple[int, int]]
    fresh: list[tuple[int, int]] = field(default_factory=list)
    weight: int = 0
    is_guide: bool = False


@dataclass
class Findings:
    valid: int = 0
    tried: int = 0
    counts: Counter = field(default_factory=Counter)
    pool: list[Kept] = field(default_factory=list)
    differences: list[tuple[str, Case]] = field(default_factory=list)
    open_buffers: set[tuple[int, int, str]] = field(default_factory=set)
    broken: set[str] = field(default_factory=set)
    seconds: float = 0.0
    is_cut_short: bool = False
    halted: str = ""
    work: int = 0
    unswept: set[tuple[int, int]] = field(default_factory=set)
    swept: set[tuple[int, int]] = field(default_factory=set)


class Search:
    def __init__(self, subject: Subject, seed: int, stop_at_first: bool = False, is_shared: Callable[[Case], bool] = lambda _: False) -> None:
        self.subject, self.is_shared = subject, is_shared
        self.rng = random.Random(seed)
        self.inputs = Inputs(subject, self.rng)
        self.reach, self.broken = Reach(subject), Broken(subject)
        self.found, self.united, self.sweep = Findings(), United(self.rng, self.inputs.words), Sweep(self)
        self.ratable = ratable_in(subject)
        self.unplanted: set[int] = set()
        self.planted: set[int] = set()
        self.given_up: set[tuple] = set()
        self.last: Kept | None = None
        self.begun, self.furthest = subject.work, float("inf")
        self.fresh_share = OFTEN
        self.guided: set[tuple] = set()
        self.most = 1 if stop_at_first else MOST_DIFFERENCES

    @property
    def is_over(self) -> bool:
        return len(self.found.differences) >= self.most

    @property
    def is_lacking(self) -> bool:
        subject, seen = self.subject, self.subject.coverage.seen | self.subject.glimpsed.seen
        return not subject.goals.outcomes | subject.sought <= seen or self.is_unread

    @property
    def is_unread(self) -> bool:
        return not self.subject.mine.unread(self.subject.coverage.seen | self.subject.glimpsed.seen) <= self.subject.left_out

    def _goes_on(self, budget: Budget) -> bool:
        valid = self.found.valid
        if valid < budget.cases or valid < budget.most and self.is_lacking:
            return True
        return valid < FURTHER * budget.cases and self.is_unread

    @property
    def is_late(self) -> bool:
        return self.spent > self.furthest

    @property
    def spent(self) -> int:
        return self.subject.work - self.begun + CASE_WORK * self.found.tried

    def _halts(self, budget: Budget) -> bool:
        found, wanted = self.found, max(budget.cases, budget.most)
        if self.is_late or found.tried > TRIES_PER_CASE * wanted:
            found.is_cut_short = found.valid < wanted
            found.halted = (ALL_WORK if self.is_late else ALL_CASES) if found.is_cut_short else ""
            return True
        return self.spent > budget.allowed and found.valid >= budget.enough

    def run(self, budget: Budget) -> Findings:
        found, started = self.found, time.monotonic()
        self.begun, self.furthest = self.subject.work, budget.furthest
        aims = [*(round(budget.cases * share) for share in AIMED_AT), *range(2 * budget.cases, budget.most, 2 * budget.cases)]
        lightened = list(LIGHTENED_AT)
        while not self.is_over and self._goes_on(budget):
            if self._halts(budget):
                break
            if aims and found.valid >= aims[0]:
                aims.pop(0)
                self.aim()
            if lightened and found.valid >= lightened[0]:
                lightened.pop(0)
                self.subject.lighten()
            self.step()
        if not self.is_over and aims:
            self.aim()
        self.sweep.run()
        if not found.differences:
            self.confirm()
        found.broken |= {f"the format of the memory given at {site - 4:#010x} is never seen to ask for a word" for site in self.unplanted - self.planted}
        found.seconds, found.work = time.monotonic() - started, self.spent
        return found

    def aim(self) -> None:
        for side in sides_of(self.subject):
            side.arm()
            Aim(self, side).run()
        if any(final.is_armed for final in self.subject.finals):
            self.subject.renew()

    def step(self) -> None:
        pool, rng, draw = self.found.pool, self.rng, self.rng.random()
        if not pool or draw < self.fresh_share:
            kept, case = None, self.inputs.fresh()
        elif self.united.rare and rng.random() < UNITED:
            kept, case = self.united.drawn()
            case = case or self.inputs.mutated(kept.case, kept.cells, kept.fresh)
        else:
            kept = self.last if draw < WALKING and self.last and self.last.weight <= LIGHT else self._picked()
            case = self.inputs.mutated(kept.case, kept.cells, kept.fresh)
        verdict = self.judge(case, kept)
        if kept is None:
            self.fresh_share = RARELY if verdict.original.fault == ENDLESS else OFTEN
        calls = [event for event in verdict.original.events if isinstance(event, Call)]
        if not verdict.case.is_long:
            self.inputs.note_calls(calls)
        if not verdict.discarded and not verdict.difference:
            self._plant(verdict.case)
        if verdict.discarded == LOOSE:
            self._empty(verdict.case)
        if verdict.discarded or verdict.difference or not calls or rng.random() >= 0.3:
            return
        storm = stormy(self.reach, self.inputs, calls, verdict.cells)
        if storm:
            self.found.counts["storm"] += 1
            self.judge(replace(case, storm=storm))

    def _picked(self) -> Kept:
        pool, rng = self.found.pool, self.rng
        first, second = (rng.choice(pool[-40:] if rng.random() < 0.5 else pool) for _ in range(2))
        if first.weight <= LIGHT or rng.random() < 0.1:
            return first
        return min(first, second, key=lambda kept: kept.weight)

    def judge(self, case: Case, parent: Kept | None = None) -> Verdict:
        found = self.found
        self.sweep.watch()
        verdict = self.subject.compare(case)
        case = verdict.case
        found.tried += 1
        found.broken |= self.broken.told(verdict.original)
        if verdict.discarded:
            found.counts[f"discarded: {verdict.discarded}"] += 1
            unwritten = self.subject.original.unwritten
            if unwritten is not None:
                found.counts[f"unset stack-{unwritten}"] += 1
            if verdict.is_partial:
                found.counts[CUT_SHORT] += 1
                self._keep_partly(verdict, case)
            elif verdict.discarded == ENDLESS and self._guides():
                found.pool.append(Kept(case, self._given(verdict), [], HEAVY, True))
            return verdict
        found.valid += 1
        found.counts["wild"] += verdict.original.is_wild
        self._note(verdict, case)
        known = set(parent.cells) if parent is not None else set(verdict.cells)
        fresh = [cell for cell in verdict.cells if cell not in known][:MOST_CELLS]
        cells = verdict.cells if len(verdict.cells) <= MOST_CELLS else self.rng.sample(verdict.cells, MOST_CELLS)
        self.last = Kept(case, cells, fresh, len(verdict.original.events))
        if not case.is_long and self.subject.keep() or not found.pool:
            found.pool.append(self.last)
        if not case.is_long:
            self.united.note(self._rated(), self.last)
        if verdict.difference:
            self._blame(case)
        else:
            self.sweep.note(case)
        return verdict

    def _rated(self) -> frozenset[tuple]:
        watch, follow = self.subject.watch, self.subject.follow
        return self.ratable & (watch.now if follow is None else watch.now | follow.now)

    def _plant(self, case: Case) -> None:
        loose = self.subject.original.loose
        self.unplanted |= loose.keys()
        self.planted |= {site for site, (_, words) in loose.items() if words}
        free = [(site, address) for site, (address, _) in loose.items() if self.subject.is_cell(address)]
        if not free or self.rng.random() >= PLANTING:
            return
        site, address = self.rng.choice(free)
        verdict = self.judge(replace(case, memory=(*case.memory, *planted_at(address, self.rng.choice((1, 2))))))
        if (not verdict.discarded or verdict.is_partial) and self.subject.original.loose.get(site, (0, 0))[1]:
            self.planted.add(site)

    def _empty(self, case: Case) -> None:
        cells = tuple((address, 0, 1) for address, _ in self.subject.original.loose.values() if self.subject.is_cell(address))
        if cells:
            self.judge(replace(case, memory=(*case.memory, *cells)))

    def _guides(self) -> bool:
        now = self.subject.watch.now
        is_new = not now <= self.subject.coverage.seen | self.subject.glimpsed.seen | self.guided
        self.guided |= now
        return is_new

    def _given(self, verdict: Verdict) -> list[tuple[int, int]]:
        return [cell for cell in verdict.cells if cell in self.subject.original.reads][:MOST_CELLS]

    def _keep_partly(self, verdict: Verdict, case: Case) -> None:
        self._note(verdict, case)
        if self.subject.glimpse(verdict, self.subject.glimpsed) and not case.is_long:
            weight = HEAVY if verdict.original.fault == ENDLESS else len(verdict.original.events)
            self.found.pool.append(Kept(case, self._given(verdict), [], weight))

    def _note(self, verdict: Verdict, case: Case) -> None:
        for event in verdict.original.events:
            if isinstance(event, Call):
                self.found.open_buffers |= {each[2] for each in event.arguments if isinstance(each, tuple) and each[2]}
        for value in self.subject.nulls:
            given = (*case.registers, *case.stack)[: len(self.inputs.words)]
            if given.count(value) == 1 and self.inputs.words[given.index(value)].form == "pointer":
                self.inputs.admits_null.add(given.index(value))

    def _blame(self, case: Case) -> None:
        difference = again(self.subject, case)
        if difference is None:
            self.found.counts[UNSTABLE] += 1
            self.subject.renew()
        elif not self.is_shared(case):
            self.found.differences.append((difference, case))

    def confirm(self) -> None:
        self.subject.is_patient = True
        with_new_processors(self.subject, self._replay)

    def _replay(self) -> None:
        received = None if self.subject.through else Received(self.subject)
        try:
            self._replay_all(received)
        finally:
            if received is not None:
                self.subject.undeclared |= received.undeclared()

    def _replay_all(self, received: Received | None) -> None:
        for kept in (each for each in self.found.pool if not each.is_guide):
            if received is not None:
                received.begin()
            verdict = self.subject.compare(kept.case)
            if verdict.is_partial:
                self.subject.glimpse(verdict, self.subject.glimpsed_for_good)
                continue
            if verdict.discarded:
                self.found.counts[UNSTABLE] += 1
                continue
            self.subject.confirm()
            if verdict.difference and not self.is_shared(kept.case):
                self.found.differences.append((verdict.difference, kept.case))
                return


def with_new_processors[Answer](subject: Subject, act: Callable[[], Answer]) -> Answer:
    held, subject.pair = (subject.pair, subject.setting, subject.watch, subject.follow, subject.early, subject.climbs, subject.finals, subject.rows, subject.counted), ()
    subject.counted, left = subject.confirmed, (subject.endless_left, subject.alike_left, subject.is_patient)
    subject.endless_left, subject.alike_left, subject.is_patient = EVERY, EVERY, True
    subject.climbs = subject.finals = subject.rows = ()
    subject.renew()
    try:
        return act()
    finally:
        subject.retire()
        subject.endless_left, subject.alike_left, subject.is_patient = left
        subject.pair, subject.setting, subject.watch, subject.follow, subject.early, subject.climbs, subject.finals, subject.rows, subject.counted = held
        subject.original, subject.ours = subject.pair


def again(subject: Subject, case: Case) -> str | None:
    return with_new_processors(subject, lambda: subject.compare(case).difference)
