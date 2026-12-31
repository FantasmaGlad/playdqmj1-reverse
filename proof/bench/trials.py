from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field, replace

from bench.case import Case
from bench.chosen import NOT_C, Planted
from bench.joint import REFUSED, SURVIVED
from bench.judge import Judge
from bench.program import Unit
from bench.search import Budget, Search, again
from bench.storm import Strict
from bench.subject import Subject

SEED = 7
MOST_WITNESSES = 8

type Witness = tuple[bool, Case]


@dataclass(frozen=True)
class Effort:
    simulated: Budget
    strict: float
    real: Budget


STEP = Effort(Budget(2_000, 5.0), 4.0, Budget(200, 4.0, 1_000_000))


def refusal(through: bool, case: Case | None) -> str:
    if case is None:
        return REFUSED
    row = asdict(case) | {"fills": [each.hex() for each in case.fills], "storm": sorted(case.storm.items())}
    return f"{REFUSED} {json.dumps([through, row])}"


def witness_of(answer: str) -> Witness | None:
    kind, _, told = answer.partition(" ")
    if kind != REFUSED or not told:
        return None
    through, row = json.loads(told)
    plain = {name: tuple(row[name]) for name in ("registers", "stack", "answers", "devices")}
    memory, fills = tuple(map(tuple, row["memory"])), tuple(map(bytes.fromhex, row["fills"]))
    storm = {rank: tuple(map(tuple, cells)) for rank, cells in row["storm"]}
    return through, replace(Case(**row), **plain, memory=memory, fills=fills, storm=storm)


def searched(judge: Judge, name: str, changed: Unit, effort: Effort) -> str:
    subject = Subject(judge.bench, name, judge.state, False, changed)
    found = Search(subject, SEED, stop_at_first=True).run(effort.simulated)
    if found.differences:
        return refusal(False, found.differences[0][1])
    met: dict[str, Case] = {}

    def confirmed(subject: Subject, case: Case) -> str | None:
        difference = again(subject, case)
        if difference is not None:
            met[difference] = case
        return difference

    cases = [kept.case for kept in found.pool]
    strict = Strict(subject, cases, SEED, confirmed)
    strict.run(effort.strict)
    apart = strict.found.keys() - judge.bench.bounds.strict.get(name, set())
    if apart:
        sound = Strict(Subject(judge.bench, name, judge.state, False), cases, SEED, again)
        if sound.run(effort.strict, apart) and (left := apart - sound.found.keys()):
            return refusal(False, met.get(strict.found[min(left)]))
    real = Search(Subject(judge.bench, name, judge.state, True, changed), SEED, stop_at_first=True).run(effort.real)
    return refusal(True, real.differences[0][1]) if real.differences else SURVIVED


def replayed(judge: Judge, name: str, changed: Unit, witnesses: Sequence[Witness]) -> str:
    for through in (False, True):
        cases = [case for each, case in witnesses if each is through]
        if not cases:
            continue
        subject = Subject(judge.bench, name, judge.state, through, changed)
        for case in cases:
            if again(subject, case) is not None and again(Subject(judge.bench, name, judge.state, through), case) is None:
                return refusal(through, case)
    return SURVIVED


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
        answer = replayed(judge, planted.name, changed, self.witnesses)
        return answer if effort is None or answer != SURVIVED else searched(judge, planted.name, changed, effort)

    def replay(self, planted: Planted) -> str:
        return self._judged(planted, None)

    def step(self, planted: Planted) -> str:
        return self._judged(planted, STEP)

    def whole(self, planted: Planted) -> str:
        return self._judged(planted, self.whole_effort)
