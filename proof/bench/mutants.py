from __future__ import annotations

import functools
import hashlib
import random
import time
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from capstone import arm

from bench.chosen import ALIKE, MOST_EACH, NOT_C, OPEN, SAME, Chosen, Planted, chosen_from
from bench.elf import read_elf
from bench.errors import Refused
from bench.files import read_text
from bench.judge import EQUAL, PARTIAL, SHORT, Judge
from bench.ours import Ours
from bench.parsed import File, file_of
from bench.plans import FAULTS_JUDGED, FAULTS_SEED, faults_row, ground_of
from bench.program import Unit
from bench.prove import WAITING
from bench.results import MUTANTS, Results
from bench.search import Budget, Search, again
from bench.session import Session
from bench.source import Edit, Fault, faults_in
from bench.storm import Strict
from bench.subject import Subject
from bench.systematic import Systematic
from bench.tree import LARGEST_SOURCE, Built
from bench.workers import LATE, STOPPED, each_apart

QUIET = ("-w",)
EMPTY = frozenset((arm.ARM_INS_MOV, arm.ARM_INS_MVN, arm.ARM_INS_BX, arm.ARM_INS_NOP))
SHOWN = 16
SEED = 7
SIMULATED_BUDGET, REAL_BUDGET = Budget(20_000, 60.0), Budget(1_000, 40.0, 4_000_000)
STRICT_SECONDS = 40.0
REFUSED, SURVIVED, EXCUSED = "refused", "survived", "excused"


@dataclass
class Tally:
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys((REFUSED, SURVIVED, EXCUSED, SAME, NOT_C), 0))
    lost: list[str] = field(default_factory=list)
    met: set[str] = field(default_factory=set)


class Late(Exception):
    pass


type Play = Callable[[Callable[[Planted], str], list[Planted]], dict[int, str]]


def _judged(counts: dict[str, int]) -> int:
    return counts[REFUSED] + counts[SURVIVED] + counts[EXCUSED]


class Mutants:
    def __init__(self, session: Session) -> None:
        self.session, self.results = session, Results(session.bench)
        self.count, self.seed = session.choice.count, session.choice.seed or FAULTS_SEED
        self.read: dict[Path, File] = {}

    def plan(self, name: str) -> dict[str, Any]:
        return faults_row(self.session, name, self.count, self.seed)

    def _own(self, name: str) -> set[str]:
        unit = self.session.bench.program.unit(name)
        own = {name, *(helper.split(".")[0] for helper in unit.closure(name).helpers)}
        return own | unit.types.dwarf.inlined_in(own)

    def _files(self, name: str) -> Iterator[File]:
        unit, tree = self.session.bench.program.unit(name), self.session.tree
        for path in dict.fromkeys((unit.source, *tree.needs(unit.source))):
            if path not in self.read:
                self.read[path] = file_of(str(path), read_text(tree.root / path, LARGEST_SOURCE))
            yield self.read[path]

    def faults(self, name: str) -> tuple[list[Fault], list[str]]:
        left, rng = self._own(name), random.Random(f"{self.seed} {name}")
        source = str(self.session.bench.program.unit(name).source)
        found: list[Fault] = []
        for file in self._files(name):
            here = left & file.bodies.keys()
            found += faults_in(file.text, frozenset(here), rng, file.path) if here else []
            left -= here
            if not left:
                break
        if any(each.path != source for each in found):
            rng.shuffle(found)
        return found, sorted(left)

    def each(self, name: str) -> list[Fault]:
        return Systematic(list(self._files(name)), self._own(name), name, random.Random(f"each {self.seed} {name}")).faults()

    def changed(self, planted: Planted) -> Unit | None:
        bench, fault = self.session.bench, planted.fault
        unit = bench.program.unit(planted.name)
        source = read_text(self.session.tree.root / fault.path, LARGEST_SOURCE)
        try:
            content, text = self.session.tree.compile_changed(unit.source, Path(fault.path), fault.planted(source), QUIET)
        except Refused:
            return None
        changed = Unit(Built(unit.source, read_elf(str(unit.source), content), lambda: text), bench.symbols)
        return changed if planted.name in changed.elf.functions else None

    def judge(self, planted: Planted) -> str:
        unit, changed = self.session.bench.program.unit(planted.name), self.changed(planted)
        if changed is None:
            return NOT_C
        if changed.closure(planted.name).fingerprint == unit.closure(planted.name).fingerprint:
            return SAME
        answer = self._tried(self.session.judge(planted.name), planted.name, changed)
        return f"{SURVIVED} {changed.closure(planted.name).fingerprint[:SHOWN]}" if answer == SURVIVED else answer

    def sorted_out(self, planted: Planted) -> str:
        unit, changed = self.session.bench.program.unit(planted.name), self.changed(planted)
        if changed is None:
            return NOT_C
        mark = changed.closure(planted.name).fingerprint
        return SAME if mark == unit.closure(planted.name).fingerprint else f"{OPEN} {mark}"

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
        (faults, unread), each, bench = self.faults(name), self.each(name), self.session.bench
        drawn = hashlib.sha256(repr((faults, each, ground_of(self.session, name))).encode()).hexdigest()
        known = {} if self.session.choice.fresh else self.results.answers(name, drawn)
        self.session.state(bench.symbols.by_name[name].module)
        excuses, some, whole = bench.bounds.mutants.get(name, set()), Tally(), Tally()
        play = functools.partial(self._answered, name, drawn, known, end)
        try:
            self._draw(name, faults, known, some, play)
            drawn_too = {faults[rank].edits for rank in known if rank < len(faults)}
            chosen = self._chosen(name, each, len(faults), known, play, drawn_too)
            self._count(chosen.planted, known, play(self.judge, chosen.planted), whole)
        except Late as late:
            return self._report(name, some, whole, Chosen(), len(faults)) | {"verdict": WAITING, "reasons": [str(late)]}
        whole.lost += [f"{_place(each)}: crashed, {cause}" for each, cause in chosen.crashed]
        report = self._report(name, some, whole, chosen, len(faults), sorted(excuses - some.met - whole.met))
        report["justified"] = len(excuses & (some.met | whole.met))
        if unread:
            report["reasons"].append(f"no fault is planted in {', '.join(unread)}: its body is in no file of the object")
            report["verdict"] = PARTIAL
        if not _judged(some.counts) and not _judged(whole.counts) and not report["reasons"]:
            report |= self._without_fault(name, report["sites"])
        return self.results.keep(name, MUTANTS, self.plan(name), report)

    def _draw(self, name: str, faults: list[Fault], known: dict[int, str], some: Tally, play: Play) -> None:
        at = 0
        while at < len(faults) and _judged(some.counts) < self.count:
            width = self.count - _judged(some.counts)
            batch = [Planted(name, rank, fault) for rank, fault in enumerate(faults[at : at + width], at)]
            at += width
            self._count(batch, known, play(self.judge, batch), some)

    def _chosen(self, name: str, each: list[Fault], first: int, known: dict[int, str], play: Play, met: Collection[tuple[str, tuple[Edit, ...]]]) -> Chosen:
        places = [Planted(name, rank, fault) for rank, fault in enumerate(each, first) if fault.edits not in met]
        causes = play(self.sorted_out, places)
        found = chosen_from(places, known, causes, len(each), random.Random(f"most {self.seed} {name}"))
        found.places, found.spared[ALIKE] = len(each), found.spared[ALIKE] + len(each) - len(places)
        return found

    def _count(self, batch: list[Planted], known: dict[int, str], causes: dict[int, str], tally: Tally) -> None:
        for planted in batch:
            answer = known.get(planted.rank)
            if answer is None:
                tally.lost.append(f"{_place(planted)}: crashed, {causes[planted.rank]}")
                continue
            kind, _, mark = answer.partition(" ")
            if kind != SURVIVED:
                tally.counts[answer] += 1
                continue
            is_excused = mark in self.session.bench.bounds.mutants.get(planted.name, set())
            tally.met.add(mark)
            tally.counts[EXCUSED if is_excused else SURVIVED] += 1
            if not is_excused:
                tally.lost.append(f"mutant {planted.name} {mark}, {_place(planted)}")

    def _without_fault(self, name: str, sites: int) -> dict[str, Any]:
        raws = [found.raw for found in Ours(self.session.bench.program.place(name)).instructions.values()]
        told = f"{sites} places, each gives the same code" if sites else "no place for a fault"
        told = f"{told}, in {len(raws)} instructions"
        if all(raw.id in EMPTY for raw in raws):
            return {"note": told}
        return {"verdict": SHORT, "reasons": [told]}

    def _answered(
        self, name: str, drawn: str, known: dict[int, str], end: float, work: Callable[[Planted], str], batch: list[Planted]
    ) -> dict[int, str]:
        causes, left = {}, [each for each in batch if each.rank not in known]
        for planted, answer, cause in each_apart(work, left, self.session.choice.jobs, end - time.monotonic()):
            if answer is None:
                causes[planted.rank] = cause
            else:
                known[planted.rank] = answer
        self.results.keep_answers(name, drawn, known)
        late = next((each for each in (STOPPED, LATE) if each in causes.values()), None)
        if late is not None:
            raise Late(late)
        return causes

    def _report(self, name: str, some: Tally, whole: Tally, chosen: Chosen, sites: int, idle: Sequence[str] = ()) -> dict[str, Any]:
        module, address = self.session.bench.symbols.by_name[name].place
        counts = {kind: some.counts[kind] + whole.counts[kind] for kind in some.counts}
        judged, played = _judged(some.counts), sum(some.counts.values())
        reasons = [f"survived: {each}" for each in dict.fromkeys((*some.lost, *whole.lost))]
        reasons += [f"mutant {name} {mark} is justified and excuses no survivor" for mark in idle]
        if chosen.unplanted:
            reasons.append(f"{chosen.unplanted} faults of a width are not planted, {MOST_EACH} at most")
        if judged < FAULTS_JUDGED and played < sites:
            reasons.append(f"{judged} faults judged, {FAULTS_JUDGED} needed, or every one of the {sites} places")
        return {
            "name": name,
            "module": module,
            "address": f"{address:#010x}",
            "mode": MUTANTS,
            "verdict": PARTIAL if reasons else EQUAL,
            "planted": _judged(counts) + counts[SAME],
            "refused": counts[REFUSED],
            "equivalent": counts[SAME] + counts[EXCUSED],
            "justified": 0,
            "not_compiled": counts[NOT_C],
            "sites": sites + len(chosen.planted) - counts[NOT_C],
            "each": chosen.shown() | {kind: whole.counts[kind] for kind in (REFUSED, SURVIVED, EXCUSED)},
            "reasons": reasons,
            "touched": [],
        }


def _place(planted: Planted) -> str:
    return f"{planted.fault.path}:{planted.fault.line}: {planted.fault.shown}"
