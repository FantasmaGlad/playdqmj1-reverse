from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

from bench.chosen import NOT_C, OPEN, SAME, Planted
from bench.errors import Refused
from bench.source import Edit, Fault
from bench.symbols import Symbols
from bench.widest import edited

GIVEN, KEPT = "given to a callee", "kept"
REFUSED, SURVIVED = "refused", "survived"
TOGETHER = 1 << 40
FOREIGN = "in another function"
ERROR = re.compile(r"^(\S.*?):(\d+):(?:\d+:)? error: (.*)$", re.MULTILINE)
PASSED_TO = re.compile(r"passing argument \d+ of '(\w+)' from incompatible pointer type")

type Play = Callable[[Callable[[Planted], str], list[Planted]], dict[int, str]]


def texts_of(places: Iterable[tuple[str, Edit]], read: Callable[[Path], str]) -> dict[Path, str]:
    found: dict[str, list[Edit]] = {}
    for path, edit in places:
        found.setdefault(path, []).append(edit)
    return {Path(path): edited(read(Path(path)), edits) for path, edits in found.items()}


def why_not_c(error: Refused, symbols: Symbols, is_foreign: Callable[[str, int], bool] = lambda _path, _line: False) -> str:
    met = set()
    for path, line, cause in ERROR.findall(str(error)):
        callee = PASSED_TO.match(cause)
        is_paired = "incompatible pointer type" not in cause
        met.add(NOT_C if is_paired else FOREIGN if is_foreign(path, int(line)) else GIVEN if callee is not None and callee[1] in symbols.by_name else NOT_C)
    return next((each for each in (NOT_C, GIVEN, FOREIGN) if each in met), NOT_C)


def ranked(name: str, faults: Sequence[Fault], turn: int = 0) -> Planted:
    told = repr([each.places for each in faults]) + (f" {turn}" if turn else "")
    mark = hashlib.sha256(told.encode()).hexdigest()
    return Planted(name, TOGETHER | int(mark[:9], 16) << 2, faults[0], tuple(faults[1:]))


@dataclass
class Joint:
    name: str
    play: Play
    known: dict[int, str]
    sort: Callable[[Planted], str]
    judge: Callable[[Planted], str]
    refused: set[str]
    survived: set[str]
    learn: Callable[[str], None] = lambda _: None
    replay: Callable[[Planted], str] | None = None
    turn: int = 0
    passed: set[str] = field(default_factory=set)
    left: dict[Fault, str] = field(default_factory=dict)
    crashed: list[str] = field(default_factory=list)

    def answer(self, work: Callable[[Planted], str], planted: Planted) -> str:
        causes = self.play(work, [planted])
        if planted.rank not in self.known:
            self.crashed.append(causes[planted.rank])
            return REFUSED
        return self.known[planted.rank]

    def met(self, faults: Sequence[Fault]) -> str:
        planted = ranked(self.name, faults)
        kind, _, mark = self.answer(self.sort, planted).partition(" ")
        if kind != OPEN:
            return self.known.get(planted.rank, REFUSED)
        if mark not in self.refused | self.survived:
            work = self.replay if self.replay is not None and mark in self.passed else self.judge
            answer = self.answer(work, replace(planted, rank=ranked(self.name, faults, self.turn).rank + 1))
            is_refused = answer.startswith(REFUSED)
            if is_refused:
                self.learn(answer)
            (self.refused if is_refused else self.survived).add(mark)
        return REFUSED if mark in self.refused else SURVIVED

    def refuse(self, faults: Sequence[Fault], answer: str) -> None:
        self.learn(answer)
        self.turn += 1
        self.passed |= self.survived
        self.survived.clear()
        self.refused.add(self.answer(self.sort, ranked(self.name, faults)).partition(" ")[2])

    def grown(self, kept: list[Fault], group: list[Fault]) -> list[Fault]:
        if not group:
            return kept
        met = self.met([*kept, *group])
        if met in (SAME, SURVIVED):
            return [*kept, *group]
        if len(group) == 1:
            other = next((each for each in group[0].turned() if self.met([*kept, each]) in (SAME, SURVIVED)), None)
            if other is not None:
                return [*kept, other]
            self.left[group[0]] = met
            return kept
        half = len(group) // 2
        return self.grown(self.grown(kept, group[:half]), group[half:])


class Lesser:
    def __init__(self, faults: Sequence[Fault], mark_of: Callable[[Iterable[tuple[str, Edit]]], str | None]) -> None:
        self.faults, self.mark_of = faults, mark_of

    def _mark(self, ranks: Iterable[int], restored: Iterable[int] = ()) -> str | None:
        return self.mark_of([
            *(each for rank in ranks for each in self.faults[rank].places), *(each for rank in restored for each in self.faults[rank].restored)
        ])

    def _apart(self, group: list[int], is_idle: Callable[[list[int]], bool]) -> list[int]:
        idle: list[int] = []
        todo = [group]
        while todo:
            some = todo.pop()
            if some and is_idle([*idle, *some]):
                idle += some
            elif len(some) > 1:
                todo += [some[len(some) // 2 :], some[: len(some) // 2]]
        return idle

    def kept(self, ours: str) -> tuple[list[int], str]:
        ranks = list(range(len(self.faults)))
        whole = self._mark(ranks)
        able = [rank for rank in ranks if self.faults[rank].restored]
        proved = self._apart(able, lambda some: self._mark(ranks, some) == whole)
        ranks = [rank for rank in ranks if rank not in proved]
        whole = self._mark(ranks) if proved else whole
        if whole == ours:
            return [], ours
        idle = self._apart(ranks, lambda some: self._mark(rank for rank in ranks if rank not in some) == whole)
        return [rank for rank in ranks if rank not in idle], hashlib.sha256(f"{ours} {whole}".encode()).hexdigest()
