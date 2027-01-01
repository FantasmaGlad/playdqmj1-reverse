from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from bench.case import Case, Outcome
from bench.difference import traits_apart

if TYPE_CHECKING:
    from bench.judge import Report
    from bench.subject import Subject

MOVES = (-8, -176, -520)
MOVED = "the original depends on where its stack lies"
MOST_IN = 1_000
MOST_SHOWN = 12


@dataclass
class Moved:
    cases: int = 0
    seen: set[tuple] = field(default_factory=set)


def _play_lower(subject: Subject, case: Case, times: int, by: int) -> Outcome:
    subject.refresh()
    subject.original.shift = by
    try:
        return subject.play(case, times)
    finally:
        subject.original.shift = 0


def is_moved(subject: Subject, case: Case, original: Outcome, ours: Outcome, times: int) -> bool:
    reached, (last, apart) = subject.reached(), traits_apart(original, ours, subject.layout)
    moves = [traits_apart(original, _play_lower(subject, case, times, by), subject.layout) for by in MOVES]
    shown = set().union(*(traits for rank, traits in moves if rank == last))
    found = any(traits and rank < last for rank, traits in moves) or bool(shown) and apart <= shown
    subject.play(case, times)
    subject.put_back(reached)
    if found:
        subject.moved.cases += 1
        subject.moved.seen |= subject.watch.now & subject.goals.outcomes
    return found


def told_of(seen: set[tuple], report: Report, subject: Subject) -> list[str]:
    count, valid = report.counts.get("moved", 0), report.cases + report.counts.get("strict cases", 0)
    reasons = [f"{count} cases beside {valid} valid ones prove nothing: {MOVED}"] if count * MOST_IN > valid else []
    only = sorted({at for _, at, _ in seen - subject.confirmed.seen})
    shown = " ".join(f"{at:#010x}" for at in only[:MOST_SHOWN])
    return [*reasons, f"seen only in cases where {MOVED}: {shown}{' ...' if len(only) > MOST_SHOWN else ''}"] if only else reasons
