from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

from bench.checks import remarks_on, used_by
from bench.judge import CRASHED, EQUAL, PROTOTYPE, REAL, SIMULATED, Part, Report
from bench.plans import plan_for, row_of
from bench.results import Results
from bench.session import Session
from bench.vectors import folder_for, write_vectors
from bench.workers import LATE, STOPPED, each_apart

WAITING = "WAITING"

type Task = tuple[str, str, int]


class Prover:
    def __init__(self, session: Session) -> None:
        self.session, self.results = session, Results(session.bench)
        self.stops = tuple(session.choice.stop_at)
        self.plans = {mode: plan_for(session, mode) for mode in session.choice.mode}
        self.vectors = None
        if session.choice.vectors is not None:
            self.vectors = folder_for(session.choice.vectors, session.tree.root)

    def _row(self, name: str, mode: str) -> dict[str, Any]:
        return row_of(self.session, name, self.plans[mode], self.stops if mode == REAL else ())

    def _work(self, task: Task) -> Part:
        name, mode, seed = task
        return self.session.judge(name).play(name, mode, self.plans[mode], seed, self.stops)

    def _concluded(self, name: str, mode: str, parts: list[Part]) -> dict[str, Any]:
        judge = self.session.judge(name)
        trial = judge.conclude(name, mode, self.plans[mode], parts, self.stops)
        if self.vectors is not None and mode == SIMULATED and trial.report.verdict == EQUAL:
            write_vectors(self.vectors, judge.subject(name, mode), trial.kept)
        return self.results.keep(name, mode, self._row(name, mode), trial.report.shown())

    def run(self) -> Iterator[dict[str, Any]]:
        session, started = self.session, time.monotonic()
        refused = self._refused()
        waiting: list[dict[str, Any]] = []
        left: list[tuple[str, str]] = []
        for name in session.names:
            for mode in self.plans:
                self.session.state(session.bench.symbols.by_name[name].module)
                held = None if session.choice.fresh or self.vectors else self.results.held(name, mode, self._row(name, mode))
                if held is None:
                    left.append((name, mode))
                elif name in refused:
                    waiting.append(held | {"held": True})
                else:
                    yield held | {"held": True}
        left.sort(key=lambda each: self.results.tries(*each))
        for report in self._played(left, session.choice.within - (time.monotonic() - started)):
            if report["name"] in refused and report["verdict"] == EQUAL:
                waiting.append(report)
            else:
                yield report
        refused = self._refused() if waiting else refused
        yield from (self._judged(report, refused) for report in waiting)

    def _refused(self) -> set[str]:
        bench, names = self.session.bench, self.session.names
        blamed = {remark.name for remark in remarks_on(bench, names) if remark.is_refusal}
        return {name for name in names if blamed and blamed & used_by(bench, [name]).keys()}

    def _played(self, left: list[tuple[str, str]], seconds: float) -> Iterator[dict[str, Any]]:
        tasks = [(name, mode, seed) for name, mode in left for seed in self.plans[mode].seeds]
        parts: dict[tuple[str, str], dict[int, Part | str]] = {}
        for (name, mode, seed), part, cause in each_apart(self._work, tasks, self.session.choice.jobs, seconds):
            same = parts.setdefault((name, mode), {})
            same[seed] = cause if part is None else part
            if len(same) < len(self.plans[mode].seeds):
                continue
            ordered = [same[each] for each in self.plans[mode].seeds]
            if any(each != LATE for each in ordered):
                self.results.note_try(name, mode)
            causes = [each for each in ordered if isinstance(each, str)]
            yield self._lost(name, mode, causes) if causes else self._concluded(name, mode, ordered)

    def _judged(self, report: dict[str, Any], refused: set[str]) -> dict[str, Any]:
        if report["name"] in refused:
            return report | {"verdict": PROTOTYPE, "reasons": ["its prototype is refused by the checks above"]}
        return report

    def _lost(self, name: str, mode: str, causes: list[str]) -> dict[str, Any]:
        module, address = self.session.bench.symbols.by_name[name].place
        died = [each for each in causes if each not in (LATE, STOPPED)]
        cause = next(iter([*died, *(each for each in causes if each == STOPPED), LATE]))
        return Report(name, module, address, mode, verdict=CRASHED if died else WAITING, reasons=[cause]).shown()
