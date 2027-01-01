from __future__ import annotations

import time
from collections.abc import Iterator
from typing import Any

from bench.checks import remarks_on, used_by
from bench.errors import Misused
from bench.judge import CRASHED, CUT, EQUAL, PROTOTYPE, REAL, SIMULATED, Part, Report
from bench.pieces import Pieces
from bench.plans import plan_for, row_of
from bench.search import ALL_WORK, CASE_WORK
from bench.session import Session
from bench.vectors import folder_for, write_vectors
from bench.workers import HALTED, LATE, STOPPED, each_apart

WAITING = "WAITING"
ELSEWHERE = "other seeds of the plan are left, run the same command without --seeds, or with these"
WAITS = HALTED | {ELSEWHERE: "seeds"}

type Task = tuple[str, str, int]
type Parts = dict[int, Part | str]


def _halted(part: Part) -> str:
    return part.findings.halted or (ALL_WORK if CUT in part.reasons else "")


def _spent(part: Part) -> int:
    return part.counts["work"] + CASE_WORK * part.findings.tried


class Prover:
    def __init__(self, session: Session) -> None:
        self.session, self.results = session, Pieces(session.bench)
        self.stops = tuple(session.choice.stop_at)
        self.plans = {mode: plan_for(session, mode) for mode in session.choice.mode}
        planned = {seed for plan in self.plans.values() for seed in plan.seeds}
        self.asked = set(session.choice.seeds or planned)
        if self.asked - planned:
            raise Misused(f"the plan has the seeds {', '.join(map(str, sorted(planned)))}")
        if session.choice.vectors is not None and session.choice.seeds:
            raise Misused("--vectors writes the cases of a whole plan, run it without --seeds")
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
        halted = next(filter(None, map(_halted, parts)), "")
        report = trial.report.shown() | {"halted": halted, "work": sum(map(_spent, parts))}
        kept = self.results.keep(name, mode, self._row(name, mode), report)
        self.results.drop_pieces(name, mode, self.plans[mode].seeds)
        return kept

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

    def _at_hand(self, name: str, mode: str) -> Parts:
        seeds, row = self.plans[mode].seeds, self._row(name, mode)
        if self.session.choice.fresh:
            self.results.drop_pieces(name, mode, self.asked & set(seeds))
        held = {} if self.vectors else {seed: self.results.held_piece(name, mode, row, seed) for seed in seeds}
        found: Parts = {seed: part for seed, part in held.items() if part is not None}
        return found | {seed: ELSEWHERE for seed in seeds if seed not in found and seed not in self.asked}

    def _played(self, left: list[tuple[str, str]], seconds: float) -> Iterator[dict[str, Any]]:
        parts: dict[tuple[str, str], Parts] = {}
        tasks: list[Task] = []
        for name, mode in left:
            same = self._at_hand(name, mode)
            missing = [(name, mode, seed) for seed in self.plans[mode].seeds if seed not in same]
            if missing:
                parts[name, mode] = same
                tasks += missing
            else:
                yield self._ended(name, mode, same)
        for (name, mode, seed), part, cause in each_apart(self._work, tasks, self.session.choice.jobs, seconds):
            same = parts[name, mode]
            same[seed] = cause if part is None else part
            if part is not None and self.vectors is None:
                self.results.keep_piece(name, mode, self._row(name, mode), seed, part)
            if len(same) == len(self.plans[mode].seeds):
                yield self._ended(name, mode, parts.pop((name, mode)))

    def _ended(self, name: str, mode: str, same: Parts) -> dict[str, Any]:
        ordered = {seed: same[seed] for seed in self.plans[mode].seeds}
        causes = {seed: each for seed, each in ordered.items() if isinstance(each, str)}
        if any(each not in (LATE, ELSEWHERE) for each in ordered.values()):
            self.results.note_try(name, mode)
        if causes:
            return self._lost(name, mode, causes)
        return self._concluded(name, mode, [each for each in ordered.values() if isinstance(each, Part)])

    def _judged(self, report: dict[str, Any], refused: set[str]) -> dict[str, Any]:
        if report["name"] in refused:
            return report | {"verdict": PROTOTYPE, "reasons": ["its prototype is refused by the checks above"]}
        return report

    def _lost(self, name: str, mode: str, causes: dict[int, str]) -> dict[str, Any]:
        module, address = self.session.bench.symbols.by_name[name].place
        died = [each for each in causes.values() if each not in WAITS]
        waits = [each for each in (*HALTED, ELSEWHERE) if each in causes.values()]
        cause = [*died, *waits][0]
        report = Report(name, module, address, mode, verdict=CRASHED if died else WAITING, reasons=[cause]).shown()
        return report | {"halted": WAITS.get(cause, ""), "left": sorted(causes)}
