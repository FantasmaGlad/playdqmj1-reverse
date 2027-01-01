from __future__ import annotations

import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from bench.answers import parted, weighed
from bench.carried import case_of, row_of_case
from bench.case import Case
from bench.chosen import NOT_C, Planted
from bench.healthy import Healthy
from bench.joint import REFUSED, SURVIVED
from bench.judge import REAL, SIMULATED, Judge
from bench.plans import STEP, Effort
from bench.program import Unit
from bench.search import CASE_WORK, Search, again
from bench.storm import Strict
from bench.subject import Subject

SEED = 7
MOST_WITNESSES = 8

type Witness = tuple[bool, Case]


def refusal(through: bool, case: Case) -> str:
    return f"{REFUSED} {json.dumps([through, row_of_case(case)])}"


def witness_of(answer: str) -> Witness | None:
    kind, _, told = answer.partition(" ")
    if kind != REFUSED or not told:
        return None
    through, row = json.loads(told)
    return through is True, case_of(row)


def searched(judge: Judge, name: str, changed: Unit, effort: Effort) -> str:
    healthy = Healthy(judge, name)
    subject = Subject(judge.bench, name, judge.state, False, changed)
    found = Search(subject, SEED, stop_at_first=True, is_shared=healthy.differs).run(effort.simulated)
    if found.differences:
        return weighed(refusal(False, found.differences[0][1]), found.valid, found.work + healthy.work)
    strict = Strict(subject, [each.case for each in found.pool], SEED, again, healthy.differs)
    strict.run(effort.strict or math.inf)
    cases, work = found.valid + strict.played, subject.work + CASE_WORK * (found.tried + strict.played) + healthy.work
    apart = strict.found.keys() - judge.bench.bounds.strict.get(name, set())
    if apart:
        return weighed(refusal(False, strict.against[min(apart)]), cases, work)
    healthy = Healthy(judge, name, REAL)
    real = Search(Subject(judge.bench, name, judge.state, True, changed), SEED, stop_at_first=True, is_shared=healthy.differs).run(effort.real)
    told = refusal(True, real.differences[0][1]) if real.differences else SURVIVED
    return weighed(told, cases + real.valid, work + real.work + healthy.work)


def replayed(judge: Judge, name: str, changed: Unit, witnesses: Sequence[Witness]) -> str:
    played = work = 0
    for mode in (SIMULATED, REAL):
        cases = [case for through, case in witnesses if through is (mode == REAL)]
        if not cases:
            continue
        subject, healthy = Subject(judge.bench, name, judge.state, mode == REAL, changed), Healthy(judge, name, mode)
        against = next((case for case in cases if again(subject, case) is not None and not healthy.differs(case)), None)
        count = len(cases) if against is None else cases.index(against) + 1
        played, work = played + count, work + subject.work + CASE_WORK * count + healthy.work
        if against is not None:
            return weighed(refusal(mode == REAL, against), played, work)
    return weighed(SURVIVED, played, work)


@dataclass
class Trials:
    judge_of: Callable[[str], Judge]
    changed: Callable[[Planted], Unit | None]
    whole_effort: Effort
    witnesses: list[Witness] = field(default_factory=list)

    def learn(self, answer: str) -> None:
        found = witness_of(answer)
        if found is not None and found not in self.witnesses:
            self.witnesses = [found, *self.witnesses][:MOST_WITNESSES]

    def _judged(self, planted: Planted, effort: Effort | None) -> str:
        changed, judge = self.changed(planted), self.judge_of(planted.name)
        if changed is None:
            return NOT_C
        first, cases, work = parted(replayed(judge, planted.name, changed, self.witnesses))
        if effort is None or first != SURVIVED:
            return weighed(first, cases, work)
        told, more, further = parted(searched(judge, planted.name, changed, effort))
        return weighed(told, cases + more, work + further)

    def replay(self, planted: Planted) -> str:
        return self._judged(planted, None)

    def step(self, planted: Planted) -> str:
        return self._judged(planted, STEP)

    def whole(self, planted: Planted) -> str:
        return self._judged(planted, self.whole_effort)
