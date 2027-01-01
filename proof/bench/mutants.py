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

from bench.answers import Answers, parted, weighed
from bench.chosen import ALIKE, MOST_EACH, NOT_C, SAME, Chosen, Planted, chosen_from
from bench.cuts import Closing, Compiled, Cuts
from bench.errors import Refused
from bench.files import read_text
from bench.joint import REFUSED, SURVIVED, TOGETHER, Play
from bench.judge import EQUAL, PARTIAL, SHORT, Judge
from bench.ours import Ours
from bench.parsed import File, file_of
from bench.pieces import Pieces
from bench.plans import FAULTS_SEED, STEP, WHOLE, faults_row, faults_wanted, ground_of
from bench.program import Unit
from bench.prove import WAITING
from bench.results import MUTANTS
from bench.session import Session
from bench.source import Edit, Fault, faults_in
from bench.systematic import Systematic
from bench.tree import LARGEST_SOURCE
from bench.trials import Trials, searched
from bench.unplanted import ONLY_READS, overlooked_in
from bench.workers import HALTED, each_apart

EMPTY = frozenset((arm.ARM_INS_MOV, arm.ARM_INS_MVN, arm.ARM_INS_BX, arm.ARM_INS_NOP))
SHOWN = 16
EXCUSED, WIDTHS = "excused", "widths"
ELSEWHERE = "other faults of the draw are left, run the same command without --faults, or with these ranks"
WAITS = {**HALTED, ELSEWHERE: "faults"}


@dataclass
class Tally:
    counts: dict[str, int] = field(default_factory=lambda: dict.fromkeys((REFUSED, SURVIVED, EXCUSED, SAME, NOT_C), 0))
    lost: list[str] = field(default_factory=list)
    met: set[str] = field(default_factory=set)


class Late(Exception):
    def __init__(self, cause: str, left: list[int] | list[str]) -> None:
        super().__init__(cause)
        self.halted, self.left = WAITS[cause], left


def _judged(counts: dict[str, int]) -> int:
    return counts[REFUSED] + counts[SURVIVED] + counts[EXCUSED]


class Mutants:
    def __init__(self, session: Session) -> None:
        self.session, self.results = session, Pieces(session.bench)
        self.count, self.seed = session.choice.count, session.choice.seed or FAULTS_SEED
        self.read: dict[Path, File] = {}
        self.compiled = Compiled(session, self._is_foreign)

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

    def _is_foreign(self, name: str, path: str, line: int) -> bool:
        own = self._own(name)
        at = [(each in own, file.lines_of(*span)) for file in self._files(name) if file.path == path for each, span in file.bodies.items()]
        return any(line in lines for _, lines in at) and not any(is_own and line in lines for is_own, lines in at)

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

    def each(self, name: str) -> Systematic:
        return Systematic(list(self._files(name)), self._own(name), name, random.Random(f"each {self.seed} {name}"), self.session.bench.symbols.by_name.keys())

    def changed(self, planted: Planted) -> Unit | None:
        try:
            return self.compiled.unit(planted.name, (place for each in planted.faults for place in each.places), True)
        except Refused:
            return None

    def judge(self, planted: Planted) -> str:
        unit, changed = self.session.bench.program.unit(planted.name), self.changed(planted)
        if changed is None:
            return NOT_C
        if changed.closure(planted.name).fingerprint == unit.closure(planted.name).fingerprint:
            return SAME
        judge = self.session.judge(planted.name)
        told, *cost = parted(searched(judge, planted.name, changed, STEP if planted.fault.is_width else WHOLE))
        kind = told.partition(" ")[0]
        return weighed(f"{SURVIVED} {changed.closure(planted.name).fingerprint[:SHOWN]}" if kind == SURVIVED else kind, *cost)

    def sorted_out(self, planted: Planted) -> str:
        return self.compiled.sorted_out(planted)

    @staticmethod
    def _tried(judge: Judge, name: str, changed: Unit) -> str:
        return parted(searched(judge, name, changed, WHOLE))[0].partition(" ")[0]

    def run(self) -> Iterator[dict[str, Any]]:
        end = time.monotonic() + self.session.choice.within
        for name in self.session.names:
            held = None if self.session.choice.fresh else self.results.held(name, MUTANTS, self.plan(name))
            yield held | {"held": True} if held is not None else self._campaign(name, end)

    def _campaign(self, name: str, end: float) -> dict[str, Any]:
        (faults, unread), systematic, bench = self.faults(name), self.each(name), self.session.bench
        each = systematic.faults()
        drawn = hashlib.sha256(repr((faults, each, ground_of(self.session, name), STEP, WHOLE)).encode()).hexdigest()
        known = Answers({} if self.session.choice.fresh else self.results.shared_answers(name, drawn))
        self.session.state(bench.symbols.by_name[name].module)
        excuses, some, whole = bench.bounds.mutants.get(name, set()), Tally(), Tally()
        play = functools.partial(self._answered, name, drawn, known, end)
        try:
            ranks = self._draw(name, faults, known, some, play)
            drawn_too = {faults[rank].edits for rank in ranks if rank in known}
            chosen = self._chosen(name, each, len(faults), known, play, drawn_too)
            self._count(chosen.planted, known, play(self.judge, chosen.planted), whole)
            cuts = Cuts(name, self.compiled, Trials(self.session.judge, self.changed, WHOLE), play, known)
            cuts.run([*self._places(name, each, len(faults), ())], chosen, len(each), Closing(self.compiled, name, systematic.files, systematic.wider))
            self._name(name, cuts, whole)
        except Late as late:
            told = {"verdict": WAITING, "reasons": [str(late)], "halted": late.halted, "left": late.left}
            return self._report(name, some, whole, Chosen(), len(faults), known) | told
        self.results.gather_answers(name, drawn, known.rows())
        whole.lost += [*(f"{_place(each)}: crashed, {cause}" for each, cause in chosen.crashed), *systematic.wider.unknown]
        report = self._report(name, some, whole, chosen, len(faults), known, sorted(excuses - some.met - whole.met))
        report["sites"] += cuts.more
        report["justified"] = len(excuses & (some.met | whole.met))
        if unread:
            report["reasons"].append(f"no fault is planted in {', '.join(unread)}: its body is in no file of the object")
            report["verdict"] = PARTIAL
        if not _judged(some.counts) and not _judged(whole.counts) and not report["reasons"]:
            report |= self._without_fault(name, report["sites"], chosen.places)
        return self.results.keep(name, MUTANTS, self.plan(name), report)

    def _draw(self, name: str, faults: list[Fault], known: Answers, some: Tally, play: Play) -> range:
        at, wanted = 0, self.count or faults_wanted(len(faults))
        while at < len(faults) and _judged(some.counts) < wanted:
            width = wanted - _judged(some.counts)
            batch = [Planted(name, rank, fault) for rank, fault in enumerate(faults[at : at + width], at)]
            at += width
            self._count(batch, known, play(self.judge, batch), some)
        return range(min(at, len(faults)))

    @staticmethod
    def _places(name: str, each: list[Fault], first: int, met: Collection[tuple[str, tuple[Edit, ...]]]) -> list[Planted]:
        return [Planted(name, rank, fault) for rank, fault in enumerate(each, first) if fault.is_width or fault.edits not in met]

    def _chosen(self, name: str, each: list[Fault], first: int, known: dict[int, str], play: Play, met: Collection[tuple[str, tuple[Edit, ...]]]) -> Chosen:
        places = self._places(name, each, first, met)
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
            elif not planted.fault.is_width:
                self._survive(planted.name, mark, _place(planted), tally)

    def _survive(self, name: str, mark: str, place: str, tally: Tally) -> None:
        is_excused = mark in self.session.bench.bounds.mutants.get(name, set())
        tally.met.add(mark)
        tally.counts[EXCUSED if is_excused else SURVIVED] += 1
        if not is_excused:
            tally.lost.append(f"mutant {name} {mark}, {place}")

    def _name(self, name: str, cuts: Cuts, tally: Tally) -> None:
        for mark, place in cuts.named:
            self._survive(name, mark, place, tally)
        tally.counts[SAME] += cuts.proved
        tally.counts[REFUSED] += cuts.refused
        tally.lost += [f"widths together: crashed, {cause}" for cause in cuts.crashed]

    def _without_fault(self, name: str, sites: int, each: int) -> dict[str, Any]:
        raws = [found.raw for found in Ours(self.session.bench.program.place(name)).instructions.values()]
        told = f"{sites} places, each gives the same code" if sites else "no place for a fault"
        told = f"{told}, in {len(raws)} instructions"
        missed = overlooked_in(list(self._files(name)), self._own(name))
        if all(raw.id in EMPTY for raw in raws) and (missed is None or not any(map(_gives_a_number, raws))):
            return {"note": told}
        if not sites and not each and missed is None:
            return {"note": f"{told}, {ONLY_READS}"}
        return {"verdict": SHORT, "reasons": [told, *([f"no form of fault reads {missed}"] if missed else [])]}

    def _answered(
        self, name: str, drawn: str, known: Answers, end: float, work: Callable[[Planted], str], batch: list[Planted]
    ) -> dict[int, str]:
        causes, left, ranks = {}, [each for each in batch if each.rank not in known], self.session.choice.faults
        known.used |= {each.rank for each in batch}
        if ranks is not None and work == self.judge:
            causes = {each.rank: ELSEWHERE for each in left if each.rank not in ranks}
            left = [each for each in left if each.rank in ranks]
        for planted, answer, cause in each_apart(work, left, self.session.choice.jobs, end - time.monotonic()):
            if answer is None:
                causes[planted.rank] = cause
            else:
                known.put(planted.rank, answer)
        if left and ranks is None:
            self.results.keep_answers(name, drawn, known.rows())
        elif left:
            self.results.keep_share(name, drawn, ranks, known.rows())
        late = next((each for each in WAITS if each in causes.values()), None)
        if late is not None:
            raise Late(late, [WIDTHS] if max(causes) >= TOGETHER else sorted(causes))
        return causes

    def _report(self, name: str, some: Tally, whole: Tally, chosen: Chosen, sites: int, known: Answers, idle: Sequence[str] = ()) -> dict[str, Any]:
        module, address = self.session.bench.symbols.by_name[name].place
        counts = {kind: some.counts[kind] + whole.counts[kind] for kind in some.counts}
        judged, played, wanted = _judged(some.counts), sum(some.counts.values()), faults_wanted(sites)
        cases, work = known.spent()
        reasons = [f"survived: {each}" for each in dict.fromkeys((*some.lost, *whole.lost))]
        reasons += [f"mutant {name} {mark} is justified and excuses no survivor" for mark in idle]
        if chosen.unplanted:
            reasons.append(f"{chosen.unplanted} faults of a width are not planted, {MOST_EACH} at most")
        if judged < wanted and played < sites:
            reasons.append(f"{judged} faults judged, {wanted} needed, or every one of the {sites} places")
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
            "cases": cases,
            "work": work,
            "halted": "",
            "reasons": reasons,
            "touched": [],
        }


def _gives_a_number(raw: arm.CsInsn) -> bool:
    return any(operand.type == arm.ARM_OP_IMM for operand in raw.operands)


def _place(planted: Planted) -> str:
    return f"{planted.fault.path}:{planted.fault.line}: {planted.fault.shown}"
