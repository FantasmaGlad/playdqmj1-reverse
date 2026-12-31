from __future__ import annotations

import hashlib
import random
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from capstone import arm

from bench.elf import read_elf
from bench.errors import Refused
from bench.files import read_text
from bench.judge import EQUAL, PARTIAL, SHORT, Judge
from bench.ours import Ours
from bench.plans import FAULTS_JUDGED, FAULTS_SEED, faults_row, ground_of
from bench.program import Unit
from bench.prove import WAITING
from bench.results import MUTANTS, Results
from bench.search import Budget, Search, again
from bench.session import Session
from bench.source import Fault, bodies_of, faults_in, tokens_of
from bench.storm import Strict
from bench.subject import Subject
from bench.tree import LARGEST_SOURCE, Built
from bench.workers import LATE, STOPPED, each_apart

QUIET = ("-w",)
EMPTY = frozenset((arm.ARM_INS_MOV, arm.ARM_INS_MVN, arm.ARM_INS_BX, arm.ARM_INS_NOP))
SHOWN = 16
SEED = 7
SIMULATED_BUDGET, REAL_BUDGET = Budget(20_000, 60.0), Budget(1_000, 40.0, 4_000_000)
STRICT_SECONDS = 40.0
REFUSED, SURVIVED, EXCUSED, SAME, NOT_C = "refused", "survived", "excused", "same code", "does not compile"


@dataclass(frozen=True)
class Planted:
    name: str
    rank: int
    fault: Fault


def _judged(counts: dict[str, int]) -> int:
    return counts[REFUSED] + counts[SURVIVED] + counts[EXCUSED]


class Mutants:
    def __init__(self, session: Session) -> None:
        self.session, self.results = session, Results(session.bench)
        self.count, self.seed = session.choice.count, session.choice.seed or FAULTS_SEED

    def plan(self, name: str) -> dict[str, Any]:
        return faults_row(self.session, name, self.count, self.seed)

    def faults(self, name: str) -> tuple[list[Fault], list[str]]:
        unit, tree = self.session.bench.program.unit(name), self.session.tree
        own = {name, *(helper.split(".")[0] for helper in unit.closure(name).helpers)}
        left, rng = own | unit.types.dwarf.inlined_in(own), random.Random(f"{self.seed} {name}")
        found: list[Fault] = []
        for path in dict.fromkeys((unit.source, *tree.needs(unit.source))):
            text = read_text(tree.root / path, LARGEST_SOURCE)
            here = left & bodies_of(tokens_of(text)).keys()
            found += faults_in(text, frozenset(here), rng, str(path)) if here else []
            left -= here
            if not left:
                break
        if any(each.path != str(unit.source) for each in found):
            rng.shuffle(found)
        return found, sorted(left)

    def judge(self, planted: Planted) -> str:
        bench, fault = self.session.bench, planted.fault
        unit = bench.program.unit(planted.name)
        source = read_text(self.session.tree.root / fault.path, LARGEST_SOURCE)
        try:
            content, text = self.session.tree.compile_changed(unit.source, Path(fault.path), fault.planted(source), QUIET)
        except Refused:
            return NOT_C
        changed = Unit(Built(unit.source, read_elf(str(unit.source), content), lambda: text), bench.symbols)
        if planted.name not in changed.elf.functions:
            return NOT_C
        if changed.closure(planted.name).fingerprint == unit.closure(planted.name).fingerprint:
            return SAME
        answer = self._tried(self.session.judge(planted.name), planted.name, changed)
        return f"{SURVIVED} {changed.closure(planted.name).fingerprint[:SHOWN]}" if answer == SURVIVED else answer

    @staticmethod
    def _tried(judge: Judge, name: str, changed: Unit) -> str:
        subject = Subject(judge.bench, name, judge.state, False, changed)
        found = Search(subject, SEED, stop_at_first=True).run(SIMULATED_BUDGET)
        if found.differences:
            return REFUSED
        strict = Strict(subject, [kept.case for kept in found.pool], SEED, again)
        strict.run(STRICT_SECONDS)
        if strict.found.keys() - judge.bench.bounds.strict.get(name, set()):
            return REFUSED
        real = Subject(judge.bench, name, judge.state, True, changed)
        return REFUSED if Search(real, SEED, stop_at_first=True).run(REAL_BUDGET).differences else SURVIVED

    def run(self) -> Iterator[dict[str, Any]]:
        end = time.monotonic() + self.session.choice.within
        for name in self.session.names:
            held = None if self.session.choice.fresh else self.results.held(name, MUTANTS, self.plan(name))
            yield held | {"held": True} if held is not None else self._campaign(name, end)

    def _campaign(self, name: str, end: float) -> dict[str, Any]:
        (faults, unread), bench = self.faults(name), self.session.bench
        drawn = hashlib.sha256(repr((faults, ground_of(self.session, name))).encode()).hexdigest()
        known = {} if self.session.choice.fresh else self.results.answers(name, drawn)
        self.session.state(bench.symbols.by_name[name].module)
        counts = {REFUSED: 0, SURVIVED: 0, EXCUSED: 0, SAME: 0, NOT_C: 0}
        lost: list[str] = []
        excuses, met = bench.bounds.mutants.get(name, set()), set()
        at = 0
        while at < len(faults) and _judged(counts) < self.count:
            width = self.count - _judged(counts)
            batch = [Planted(name, rank, fault) for rank, fault in enumerate(faults[at : at + width], at)]
            at += width
            causes = self._answered(name, drawn, known, [each for each in batch if each.rank not in known], end)
            late = next((each for each in (STOPPED, LATE) if each in causes.values()), None)
            if late is not None:
                return self._report(name, counts, [], len(faults)) | {"verdict": WAITING, "reasons": [late]}
            for planted in batch:
                answer = known.get(planted.rank)
                if answer is None:
                    lost.append(f"{planted.fault.path}:{planted.fault.line}: {planted.fault.shown}: crashed, {causes[planted.rank]}")
                    continue
                kind, _, mark = answer.partition(" ")
                if kind != SURVIVED:
                    counts[answer] += 1
                    continue
                met.add(mark)
                counts[EXCUSED if mark in excuses else SURVIVED] += 1
                if mark not in excuses:
                    lost.append(f"mutant {name} {mark}, {planted.fault.path}:{planted.fault.line}: {planted.fault.shown}")
        report = self._report(name, counts, lost, len(faults), sorted(excuses - met)) | {"justified": len(excuses & met)}
        if unread:
            report["reasons"].append(f"no fault is planted in {', '.join(unread)}: its body is in no file of the object")
            report["verdict"] = PARTIAL
        if not _judged(counts) and not report["reasons"]:
            report |= self._without_fault(name, report["sites"])
        return self.results.keep(name, MUTANTS, self.plan(name), report)

    def _without_fault(self, name: str, sites: int) -> dict[str, Any]:
        raws = [found.raw for found in Ours(self.session.bench.program.place(name)).instructions.values()]
        told = f"{sites} places, each gives the same code" if sites else "no place for a fault"
        told = f"{told}, in {len(raws)} instructions"
        if all(raw.id in EMPTY for raw in raws):
            return {"note": told}
        return {"verdict": SHORT, "reasons": [told]}

    def _answered(self, name: str, drawn: str, known: dict[int, str], batch: list[Planted], end: float) -> dict[int, str]:
        causes = {}
        for planted, answer, cause in each_apart(self.judge, batch, self.session.choice.jobs, end - time.monotonic()):
            if answer is None:
                causes[planted.rank] = cause
            else:
                known[planted.rank] = answer
        self.results.keep_answers(name, drawn, known)
        return causes

    def _report(self, name: str, counts: dict[str, int], lost: list[str], sites: int, idle: Sequence[str] = ()) -> dict[str, Any]:
        module, address = self.session.bench.symbols.by_name[name].place
        judged, played = _judged(counts), sum(counts.values())
        reasons = [f"survived: {each}" for each in lost]
        reasons += [f"mutant {name} {mark} is justified and excuses no survivor" for mark in idle]
        if judged < FAULTS_JUDGED and played < sites:
            reasons.append(f"{judged} faults judged, {FAULTS_JUDGED} needed, or every one of the {sites} places")
        return {
            "name": name,
            "module": module,
            "address": f"{address:#010x}",
            "mode": MUTANTS,
            "verdict": PARTIAL if reasons else EQUAL,
            "planted": judged + counts[SAME],
            "refused": counts[REFUSED],
            "equivalent": counts[SAME] + counts[EXCUSED],
            "justified": 0,
            "not_compiled": counts[NOT_C],
            "sites": sites - counts[NOT_C],
            "reasons": reasons,
            "touched": [],
        }


