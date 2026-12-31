from __future__ import annotations

import random
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from bench.aim import Aim, sides_of
from bench.case import Call, Case, Verdict
from bench.inputs import Inputs
from bench.received import Received
from bench.storm import Reach, stormy
from bench.subject import Subject

MOST_DIFFERENCES = 3
TRIES_PER_CASE = 50
WALKING = 0.4
LIGHT = 12
MOST_CELLS = 1_000
UNSTABLE = "unstable"
AIMED_AT = (0.25, 0.6, 0.95)
LIGHTENED_AT = (50, 400, 2_000)


@dataclass(frozen=True)
class Budget:
    cases: int
    seconds: float
    work: int = 0
    most: int = 0


@dataclass
class Kept:
    case: Case
    cells: list[tuple[int, int]]
    fresh: list[tuple[int, int]] = field(default_factory=list)
    weight: int = 0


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


class Search:
    def __init__(self, subject: Subject, seed: int, stop_at_first: bool = False) -> None:
        self.subject = subject
        self.rng = random.Random(seed)
        self.inputs = Inputs(subject, self.rng)
        self.reach = Reach(subject)
        self.found = Findings()
        self.given_up: set[tuple] = set()
        self.last: Kept | None = None
        self.end = float("inf")
        self.most = 1 if stop_at_first else MOST_DIFFERENCES

    @property
    def is_over(self) -> bool:
        return len(self.found.differences) >= self.most

    @property
    def is_lacking(self) -> bool:
        return not self.subject.goals.outcomes | self.subject.sought <= self.subject.coverage.seen

    @property
    def is_late(self) -> bool:
        return time.monotonic() > self.end

    def run(self, budget: Budget) -> Findings:
        found, started, begun = self.found, time.monotonic(), self.subject.work
        self.end = started + budget.seconds
        aims = [*(round(budget.cases * share) for share in AIMED_AT), *range(2 * budget.cases, budget.most, 2 * budget.cases)]
        lightened = list(LIGHTENED_AT)
        while not self.is_over and (found.valid < budget.cases or found.valid < budget.most and self.is_lacking):
            if self.is_late or found.tried > TRIES_PER_CASE * max(budget.cases, budget.most):
                found.is_cut_short = True
                break
            if budget.work and self.subject.work - begun > budget.work:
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
        if not found.differences:
            self.confirm()
        found.seconds = time.monotonic() - started
        return found

    def aim(self) -> None:
        for side in sides_of(self.subject):
            Aim(self, side).run()

    def step(self) -> None:
        pool, rng, draw = self.found.pool, self.rng, self.rng.random()
        if not pool or draw < 0.1:
            kept, case = None, self.inputs.fresh()
        else:
            kept = self.last if draw < WALKING and self.last and self.last.weight <= LIGHT else self._picked()
            case = self.inputs.mutated(kept.case, kept.cells, kept.fresh)
        verdict = self.judge(case, kept)
        calls = [event for event in verdict.original.events if isinstance(event, Call)]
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
        verdict = self.subject.compare(case)
        case = verdict.case
        found.tried += 1
        found.broken |= self.subject.broken_bounds(verdict.original)
        if verdict.discarded:
            found.counts[f"discarded: {verdict.discarded}"] += 1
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
        if verdict.difference:
            self._blame(case)
        return verdict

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
        else:
            self.found.differences.append((difference, case))

    def confirm(self) -> None:
        with_new_processors(self.subject, self._replay)

    def _replay(self) -> None:
        received = None if self.subject.through else Received(self.subject)
        try:
            self._replay_all(received)
        finally:
            if received is not None:
                self.subject.undeclared |= received.undeclared()

    def _replay_all(self, received: Received | None) -> None:
        for kept in self.found.pool:
            if received is not None:
                received.begin()
            verdict = self.subject.compare(kept.case)
            if verdict.discarded:
                self.found.counts[UNSTABLE] += 1
                continue
            self.subject.confirm()
            if verdict.difference:
                self.found.differences.append((verdict.difference, kept.case))
                return


def with_new_processors[Answer](subject: Subject, act: Callable[[], Answer]) -> Answer:
    held, subject.pair = (subject.pair, subject.watch, subject.follow, subject.early, subject.counted), ()
    subject.counted = subject.confirmed
    subject.renew()
    try:
        return act()
    finally:
        subject.retire()
        subject.pair, subject.watch, subject.follow, subject.early, subject.counted = held
        subject.original, subject.ours = subject.pair


def again(subject: Subject, case: Case) -> str | None:
    return with_new_processors(subject, lambda: subject.compare(case).difference)
