from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any

from bench.case import Case
from bench.decode import EQUAL as NEVER_EQUAL
from bench.decode import TAKEN
from bench.layout import rank_of
from bench.objects import CROSSED, FOLLOWED, UNMEASURED
from bench.search import UNSTABLE, Budget, Findings, Kept, Search, again
from bench.storm import MOST_SECONDS, Strict
from bench.subject import ALIGNMENT, Subject
from bench.states import State
from bench.watch import Coverage
from bench.workbench import Bench

EQUAL, SHORT, PARTIAL, DIVERGES = "equal", "SHORT", "PARTIAL", "DIVERGES"
CRASHED, PROTOTYPE = "CRASHED", "PROTOTYPE"
SIMULATED, REAL, STRICT = "simulated", "real", "strict"
MODES = (SIMULATED, STRICT, REAL)
LEAST_REAL = 500
UNDECLARED = "discarded: undeclared argument"
MOST_SHOWN = 12
CUT = "the comparison after every call is stopped by the clock"


@dataclass(frozen=True)
class Plan:
    seeds: tuple[int, ...]
    budget: Budget
    least: int


PLANS = {
    SIMULATED: Plan((1, 2, 3, 4), Budget(10_000, 220.0), 10_000),
    STRICT: Plan((1,), Budget(2_000, 130.0, most=40_000), 2_000),
    REAL: Plan((3,), Budget(10_000, 230.0, 30_000_000), LEAST_REAL),
}


@dataclass
class Report:
    name: str
    module: str
    address: int
    mode: str
    verdict: str = CRASHED
    cases: int = 0
    least: int = 0
    reached: int = 0
    outcomes: int = 0
    infeasible: int = 0
    reasons: list[str] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    cuts: str = ""
    carries: str = ""
    seconds: float = 0.0
    touched: list[str] = field(default_factory=list)
    stopped_at: list[str] = field(default_factory=list)
    state: str = ""

    def shown(self) -> dict[str, Any]:
        return asdict(self) | {"address": f"{self.address:#010x}"}


@dataclass
class Part:
    findings: Findings
    confirmed: Coverage
    undeclared: set[str]
    touched: set[str]
    cut_places: int
    counts: Counter = field(default_factory=Counter)
    reasons: list[str] = field(default_factory=list)


@dataclass
class Trial:
    report: Report
    kept: list[Case]
    difference: tuple[str, Case] | None


def _listed(kind: str, addresses: set[int]) -> list[str]:
    if not addresses:
        return []
    shown = " ".join(f"{address:#010x}" for address in sorted(addresses)[:MOST_SHOWN])
    return [f"{kind}: {shown}{' ...' if len(addresses) > MOST_SHOWN else ''}"]


class Judge:
    def __init__(self, bench: Bench, state: State) -> None:
        self.bench, self.state = bench, state

    def subject(self, name: str, mode: str, stops: tuple[str, ...] = ()) -> Subject:
        return Subject(self.bench, name, self.state, mode == REAL, cuts=stops if mode == REAL else ())

    def play(self, name: str, mode: str, plan: Plan, seed: int, stops: tuple[str, ...] = ()) -> Part:
        subject = self.subject(name, mode, stops)
        findings = Search(subject, seed).run(plan.budget)
        part = Part(findings, subject.confirmed, subject.undeclared, subject.touched, sum(map(len, subject.watch.cuts.values())))
        if mode == STRICT and not findings.differences:
            self._be_strict(part, subject, [each.case for each in findings.pool], seed)
        part.counts = findings.counts | Counter(part.counts) | Counter(work=subject.work)
        subject.retire()
        findings.pool = [Kept(each.case, []) for each in findings.pool]
        return part

    def conclude(self, name: str, mode: str, plan: Plan, parts: list[Part], stops: tuple[str, ...] = ()) -> Trial:
        subject = Subject(self.bench, name, self.state, mode == REAL, cuts=stops if mode == REAL else (), is_played=False)
        findings = [part.findings for part in parts]
        for part in parts:
            subject.confirmed.seen |= part.confirmed.seen
            subject.confirmed.blocks |= part.confirmed.blocks
            subject.undeclared |= part.undeclared
        report = Report(name, subject.function.module, subject.function.address, mode, stopped_at=list(subject.cuts))
        report.state = f"{self.state.name}, {report.module} laid over it" if self.state.is_overlaid else self.state.name
        report.cases, report.least = sum(found.valid for found in findings), min(found.valid for found in findings)
        report.seconds = round(sum(found.seconds for found in findings), 2)
        counts = sum((part.counts for part in parts), Counter())
        report.counts = {name: count for name, count in sorted(counts.items()) if count}
        report.reasons = [reason for part in parts for reason in part.reasons]
        self._measure(report, subject, parts[0].cut_places)
        difference = next((each for found in findings for each in found.differences), None)
        self._conclude(report, subject, plan, findings, difference)
        report.touched = sorted(set().union(*(part.touched for part in parts)))
        return Trial(report, [each.case for found in findings for each in found.pool], difference)

    def try_out(self, name: str, mode: str, plan: Plan, stops: tuple[str, ...] = ()) -> Trial:
        return self.conclude(name, mode, plan, [self.play(name, mode, plan, seed, stops) for seed in plan.seeds], stops)

    @staticmethod
    def _measure(report: Report, subject: Subject, cut_places: int) -> None:
        seen, goals = subject.confirmed.seen, subject.goals
        report.outcomes, report.reached = len(goals.outcomes), len(goals.outcomes & seen)
        report.infeasible = len(subject.infeasible)
        carries = {each[1:] for each in seen if each[0] == "carry"}
        report.carries = f"{len(carries)}/{2 * len(subject.flags.lows & subject.flags.setters.keys())}"
        wide = {each[1:3] for each in seen if each[0] == "cut" and each[3]}
        report.cuts = f"{len(wide)}/{cut_places}"

    @staticmethod
    def _be_strict(part: Part, subject: Subject, kept: list[Case], seed: int) -> None:
        strict = Strict(subject, kept, seed, again)
        if not strict.run(MOST_SECONDS):
            part.reasons.append(CUT)
        excused = subject.bench.bounds.strict.get(subject.name, set())
        for cell, site in sorted(strict.found.keys() - excused):
            part.reasons.append(f"strict {subject.name} {cell} {site:#010x} is not justified")
        for cell, site in sorted(excused - strict.expected()):
            part.reasons.append(f"strict {subject.name} {cell} {site:#010x} is justified and never seen")
        shown = " ".join(f"{cell}@{site:#010x}" for cell, site in strict.unproved()[:MOST_SHOWN])
        if shown and CUT not in part.reasons:
            part.reasons.append(f"cells that no valid case changes after a call: {shown}")
        part.counts["strict"] = len(strict.found)
        part.counts["strict cases"] = strict.played

    @staticmethod
    def _conclude(
        report: Report, subject: Subject, plan: Plan, findings: list[Findings], difference: tuple[str, Case] | None
    ) -> None:
        unjustified = [reason for reason in report.reasons if reason.endswith("not justified")]
        if difference is not None:
            report.reasons.insert(0, difference[0])
            report.verdict = DIVERGES
        elif unjustified:
            report.verdict = DIVERGES
        elif report.counts.get(UNDECLARED) or subject.undeclared:
            read = ", ".join(sorted(subject.undeclared)) or "a word of the stack above its entry"
            report.reasons.append(f"the original reads {read}, which its prototype does not declare")
            report.verdict = PROTOTYPE
        elif CUT in report.reasons:
            report.verdict = SHORT
        elif report.least < plan.least or any(found.is_cut_short for found in findings):
            late = ", stopped by the clock" if any(found.is_cut_short for found in findings) else ""
            report.reasons.append(f"{report.least} valid cases, {plan.least} needed{late}")
            report.verdict = SHORT
        else:
            report.reasons += holes_of(subject, report.mode, findings)
            report.verdict = PARTIAL if report.reasons else EQUAL


def holes_of(subject: Subject, mode: str, findings: list[Findings]) -> list[str]:
    seen, goals = subject.confirmed.seen, subject.goals
    unstable = sum(found.counts[UNSTABLE] for found in findings)
    reasons = [f"{unstable} cases do not repeat on new processors"] if unstable else []
    for address, outcome in sorted(subject.infeasible):
        if is_reached(subject, address, outcome):
            reasons.append(f"{address:#010x} {outcome} is said infeasible and is reached")
        elif not is_meaningful(subject, address, outcome):
            reasons.append(f"{address:#010x} {outcome} is said infeasible and the instruction has no such outcome")
    reasons += _open_ends(subject, {each for found in findings for each in found.open_buffers})
    reasons += sorted({each for found in findings for each in found.broken})
    reasons += _listed("what these do to the processor is not compared", subject.code.strangers() | subject.strangers())
    if mode == REAL:
        return reasons
    reasons += _doubtful_arguments(subject)
    for _, address, side in sorted(goals.outcomes - seen)[:MOST_SHOWN]:
        reasons.append(f"never seen: {address:#010x} {'taken' if side is True else 'passed' if side is False else f'case {side}'}")
    if mode == STRICT:
        return reasons
    step = 2 if subject.function.is_thumb else 4
    reasons += _listed("never executed", goals.instructions - subject.confirmed.executed(step))
    unseen = {each for each in goals.stores if ("store", *each) not in seen}
    silent = {each[0] for each in unseen if ("silent", *each) in seen or ("frame", *each) not in seen}
    reasons += _listed("stores never seen to change memory", silent)
    reasons += _listed("comparisons never seen at equality", {at for at in goals.equalities if ("near", at, 0) not in seen})
    return reasons


def _doubtful_arguments(subject: Subject) -> list[str]:
    found = []
    for address, name in sorted(subject.placed.targets.items()):
        function = subject.callee(address)
        if function is None or name not in subject.unit.types.prototypes:
            continue
        declared = len(subject.layout_of(address).words)
        doubts = [argument for argument, reason in function.flow.uncertain if reason != ALIGNMENT and rank_of(argument) >= declared]
        found += [f"{name} may read {argument}, which its prototype does not declare" for argument in doubts]
    return found


def _open_ends(subject: Subject, ends: set[tuple[int, int, str]]) -> list[str]:
    told = {
        UNMEASURED: "<bytes> is needed: the original fills more of this stack object",
        CROSSED: "is too short: the original fills more of this stack object",
        FOLLOWED: "may be too short: the original fills what follows, and the map does not bound what this function reaches",
    }
    found = []
    for callee, word, end in sorted(ends):
        layout, function = subject.layout_of(callee), subject.callee(callee)
        if end == FOLLOWED and function is not None:
            reach = subject.bench.game.reach(function, word)
            if reach.is_whole and reach.bytes <= layout.words[word].size:
                continue
        name = subject.placed.targets.get(callee, f"{callee:#010x}")
        found.append(f"buffer {name} {layout.ranks[word]} {told[end]}")
    return found


def is_reached(subject: Subject, address: int, outcome: str) -> bool:
    seen = subject.confirmed.seen
    if outcome == NEVER_EQUAL:
        return ("near", address, 0) in seen
    if ("outcome", address, outcome == TAKEN) in seen:
        return True
    return outcome == TAKEN and any(("case", *each) in seen for each in _case_at(subject, address))


def is_meaningful(subject: Subject, address: int, outcome: str) -> bool:
    found = subject.code.instructions.get(address)
    if found is None:
        return False
    if outcome == NEVER_EQUAL:
        return address in subject.flags.feeds
    return found.is_conditional or outcome == TAKEN and bool(_case_at(subject, address))


def _case_at(subject: Subject, address: int) -> list[tuple[int, int]]:
    return [
        (jump.address, (address - jump.first) // 4)
        for jump in subject.code.jumps.values()
        if jump.first <= address < jump.first + 4 * jump.cases
    ]
