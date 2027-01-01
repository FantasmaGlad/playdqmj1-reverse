from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any

from bench.above import ABOVE
from bench.case import ENDLESS, UNDEFINED, Case
from bench.decode import EQUAL as NEVER_EQUAL
from bench.decode import TAKEN
from bench.deeper import moving
from bench.layout import rank_of
from bench.loops import LAST
from bench.machine import WORD
from bench.objects import CROSSED, FOLLOWED, UNMEASURED
from bench.moved import told_of
from bench.ours import BYTES, ON_STACK, Goal
from bench.partly import Glimpses, seen_only_there
from bench.rows import ROW, ranks_of, told_rows
from bench.search import UNSTABLE, Budget, Findings, Kept, Search, again
from bench.storm import MOST_WORK, Key, Strict, Trials, joined_in, told_strict
from bench.pointed import ALIGNMENT
from bench.subject import Subject
from bench.swept import left_by, name_unswept, told_unswept
from bench.states import State
from bench.turns import BIT
from bench.watch import Coverage, Seen
from bench.workbench import Bench

EQUAL, SHORT, PARTIAL, DIVERGES = "equal", "SHORT", "PARTIAL", "DIVERGES"
HIGHER, CRASHED, PROTOTYPE = "above", "CRASHED", "PROTOTYPE"
SIMULATED, REAL, STRICT = "simulated", "real", "strict"
MODES = (SIMULATED, STRICT, REAL)
LEAST_REAL, MOST_SHOWN = 500, 12
UNDECLARED = "discarded: undeclared argument"
CUT = "the comparison after every call ran out of its work"


@dataclass(frozen=True)
class Plan:
    seeds: tuple[int, ...]
    budget: Budget
    least: int


PLANS = {
    SIMULATED: Plan((1, 2, 3, 4), Budget(10_000, 220.0), 10_000),
    STRICT: Plan((1, 2, 3, 4), Budget(2_000, 130.0, most=10_000), 2_000),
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
    ours: str = ""
    cuts: str = ""
    carries: str = ""
    seconds: float = 0.0
    touched: list[str] = field(default_factory=list)
    stopped_at: list[str] = field(default_factory=list)
    state: str = ""
    unread: list[str] = field(default_factory=list)
    undefined: list[str] = field(default_factory=list)
    endless: list[str] = field(default_factory=list)
    unswept: list[str] = field(default_factory=list)

    def shown(self) -> dict[str, Any]:
        return asdict(self) | {"address": f"{self.address:#010x}"}


@dataclass
class Part:
    findings: Findings
    confirmed: Coverage
    undeclared: set[str]
    touched: set[str]
    cut_places: int
    glimpsed: Glimpses
    counts: Counter = field(default_factory=Counter)
    reasons: list[str] = field(default_factory=list)
    early: dict[str, tuple[int, Case]] = field(default_factory=dict)
    moved: set[tuple] = field(default_factory=set)
    strict: dict[Key, Trials] = field(default_factory=dict)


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


def _told_early(register: str, address: int, case: Case) -> str:
    registers = " ".join(f"{value & WORD:#x}" for value in case.registers)
    memory = ", ".join(f"{at:#010x} {size} = {value & (1 << 8 * size) - 1:#x}" for at, value, size in case.memory[:MOST_SHOWN])
    more = f" and {len(case.memory) - MOST_SHOWN} more" if len(case.memory) > MOST_SHOWN else ""
    return (
        f"{register} is read at {address:#010x} as the caller left it, with registers {registers} stack {case.stack} "
        f"answers {case.answers} memory {memory or 'of the state'}{more}"
    )


class Judge:
    def __init__(self, bench: Bench, state: State) -> None:
        self.bench, self.state = bench, state

    def subject(self, name: str, mode: str, stops: tuple[str, ...] = ()) -> Subject:
        return Subject(self.bench, name, self.state, mode == REAL, cuts=stops if mode == REAL else ())

    def play(self, name: str, mode: str, plan: Plan, seed: int, stops: tuple[str, ...] = ()) -> Part:
        subject = self.subject(name, mode, stops)
        findings = Search(subject, seed).run(plan.budget)
        cut_places = sum(map(len, subject.watch.cuts.values()))
        part = Part(findings, subject.confirmed, subject.undeclared, subject.repairs.touched, cut_places, subject.glimpsed_for_good)
        part.early, part.moved = subject.early_reads, subject.moved.seen
        if mode == STRICT and not findings.differences:
            self._be_strict(part, subject, [each.case for each in findings.pool if not each.is_guide], seed)
        part.counts = findings.counts | Counter(part.counts) | Counter(work=subject.work, moved=subject.moved.cases)
        subject.retire()
        findings.pool = [Kept(each.case, []) for each in findings.pool if not each.is_guide]
        return part

    def conclude(self, name: str, mode: str, plan: Plan, parts: list[Part], stops: tuple[str, ...] = ()) -> Trial:
        subject = Subject(self.bench, name, self.state, mode == REAL, cuts=stops if mode == REAL else (), is_played=False)
        findings = [part.findings for part in parts]
        for part in parts:
            subject.confirmed.seen |= part.confirmed.seen
            subject.confirmed.blocks |= part.confirmed.blocks
            subject.undeclared |= part.undeclared | part.early.keys()
            subject.early_reads = part.early | subject.early_reads
        report = Report(name, subject.function.module, subject.function.address, mode, stopped_at=list(subject.cuts))
        report.state = f"{self.state.name}, {report.module} laid over it" if self.state.is_overlaid else self.state.name
        report.cases, report.least = sum(found.valid for found in findings), min(found.valid for found in findings)
        report.seconds = round(sum(found.seconds for found in findings), 2)
        counts = sum((part.counts for part in parts), Counter())
        report.counts = {name: count for name, count in sorted(counts.items()) if count}
        report.reasons = list(dict.fromkeys(reason for part in parts for reason in part.reasons))
        self._add_strict(report, parts)
        report.reasons += [_told_early(register, *read) for register, read in sorted(subject.early_reads.items())]
        if report.cases and not subject.through:
            report.unread = [each for each in subject.function.flow.unusual if each not in subject.undeclared | subject.unset.places]
        name_unswept(report, left_by(findings), subject.mine)
        self._add_glimpses(report, subject, [part.glimpsed for part in parts])
        self._measure(report, subject, parts[0].cut_places)
        report.reasons += told_of(set().union(*(part.moved for part in parts)), report, subject)
        report.touched = sorted(set().union(*(part.touched for part in parts)))
        report.reasons += subject.unset.never_read(report.touched) if mode == SIMULATED else []
        difference = next((each for found in findings for each in found.differences), None)
        self._conclude(report, subject, plan, findings, difference)
        return Trial(report, [each.case for found in findings for each in found.pool], difference)

    def try_out(self, name: str, mode: str, plan: Plan, stops: tuple[str, ...] = ()) -> Trial:
        return self.conclude(name, mode, plan, [self.play(name, mode, plan, seed, stops) for seed in plan.seeds], stops)

    def _add_strict(self, report: Report, parts: list[Part]) -> None:
        trials = joined_in(part.strict for part in parts)
        if any(each.is_found for each in trials.values()):
            report.counts["strict"] = sum(each.is_found for each in trials.values())
        if report.mode == STRICT and not any(part.findings.differences for part in parts):
            report.reasons += told_strict(report.name, trials, self.bench.bounds.strict.get(report.name, set()), CUT in report.reasons)

    @staticmethod
    def _add_glimpses(report: Report, subject: Subject, glimpsed: list[Glimpses]) -> None:
        confirmed, together = subject.confirmed, Glimpses()
        for glimpses in glimpsed:
            for kind, coverage in glimpses.kinds.items():
                together.add(kind, coverage.seen - confirmed.seen, coverage.blocks)
        found = {
            kind: [*seen_only_there(subject.goals, subject.wanted, coverage.seen), *_bytes_only_there(subject, coverage.seen)]
            for kind, coverage in together.kinds.items()
        }
        report.undefined = found.get(UNDEFINED, [])
        report.endless = [each for each in found.get(ENDLESS, []) if each not in report.undefined]
        for coverage in together.kinds.values():
            confirmed.seen |= coverage.seen
            confirmed.blocks |= coverage.blocks

    @staticmethod
    def _measure(report: Report, subject: Subject, cut_places: int) -> None:
        seen, goals = subject.confirmed.seen, subject.goals
        report.outcomes, report.reached = len(goals.outcomes), len(goals.outcomes & seen)
        report.ours = "" if subject.through else f"{len(subject.wanted & seen)}/{len(subject.wanted)}"
        report.infeasible = len(subject.infeasible)
        carries = {each[1:] for each in seen if each[0] == "carry"}
        report.carries = f"{len(carries)}/{2 * len(subject.flags.lows & subject.flags.setters.keys())}"
        wide = {each[1:3] for each in seen if each[0] == "cut" and each[3]}
        report.cuts = f"{len(wide)}/{cut_places}"

    @staticmethod
    def _be_strict(part: Part, subject: Subject, kept: list[Case], seed: int) -> None:
        strict = Strict(subject, kept, seed, again)
        if not strict.run(MOST_WORK):
            part.reasons.append(CUT)
        part.strict = strict.trials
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
            late = next((f", it ran out of {found.halted}" for found in findings if found.is_cut_short), "")
            report.reasons.append(f"{report.least} valid cases, {plan.least} needed{late}")
            report.verdict = SHORT
        else:
            report.reasons += holes_of(subject, report.mode, findings) + told_unswept(subject, report.mode == SIMULATED, findings)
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
    due = frozenset(each for each in subject.owed(seen) if each[0] == HIGHER)
    rows = frozenset(each for each in due if each[2].startswith(ROW))
    owed = due - rows
    for _, address, side in sorted(goals.outcomes - seen | owed)[:MOST_SHOWN]:
        told = side if isinstance(side, str) else "taken" if side is True else "passed" if side is False else f"case {side}"
        reasons.append(f"never seen: {address:#010x} {told}")
    left: dict[int, list[int]] = {}
    for _, address, name in rows:
        left.setdefault(address, []).append(int(name.removeprefix(ROW)))
    reasons += told_rows(left)
    reasons += _holes_in_ours(subject)
    if mode == STRICT:
        return reasons
    step = 2 if subject.function.is_thumb else 4
    reasons += _listed("never executed", goals.instructions - subject.confirmed.executed(step))
    unseen = {each for each in goals.stores if ("store", *each) not in seen}
    silent = {each[0] for each in unseen if ("silent", *each) in seen or ("frame", *each) not in seen}
    reasons += _listed("stores never seen to change memory", silent)
    reasons += _listed("comparisons never seen at equality", {at for at in goals.equalities if ("near", at, 0) not in seen})
    return reasons


def _read_of(subject: Subject, seen: set[Seen]) -> frozenset[Goal]:
    return frozenset(each.goal(at) for each in subject.loose for at in range(each.low, each.high) if (BYTES, at) in seen)


def _bytes_only_there(subject: Subject, seen: set[Seen]) -> list[str]:
    read = _read_of(subject, seen)
    bases = sorted({goal[1] for goal in read})
    together = (subject.mine.told_together(frozenset(goal for goal in read if goal[1] == base)) for base in bases)
    return [f"ours {base:#010x} {outcome}" for base, (_, outcome) in zip(bases, together, strict=True)]


def _holes_in_ours(subject: Subject) -> list[str]:
    seen, mine, given = subject.confirmed.seen, subject.mine, f"ours {subject.name}"
    reasons = _listed("what these do in ours is not followed", mine.puzzles)
    bytes_of_ours = {each.goal(at) for each in subject.loose for at in range(each.low, each.high)}
    read = _read_of(subject, seen)
    deep = {("ours", at, ON_STACK, 0) for at in mine.values.unsure} | mine.lent()
    for mark, place, outcome in sorted(subject.lines):
        goals = subject.excused.get((place, outcome), frozenset())
        others = frozenset().union(*(each for line, each in subject.excused.items() if line != (place, outcome)))
        if mark != subject.mark:
            reasons.append(f"{given} {mark} {place} {outcome} is justified for another object, this one is {subject.mark}")
        elif not goals:
            reasons.append(f"{given} {mark} {place} {outcome} is justified and there is no such outcome")
        elif goals & seen or goals & read:
            reasons.append(f"{given} {mark} {place} {outcome} is justified and is seen")
        elif not goals - bytes_of_ours - deep <= mine.walk(others).goals:
            reasons.append(f"{given} {mark} {place} {outcome} is justified and follows from the other lines")
    left = mine.unread(seen) - subject.left_out
    for base in sorted({goal[1] for goal in left}):
        place, outcome = mine.told_together(frozenset(goal for goal in left if goal[1] == base))
        reasons.append(f"bytes of an object of ours never read, beside others that are: {given} {subject.mark} {place} {outcome}")
    return reasons + _never_seen(subject)


def _never_seen(subject: Subject) -> list[str]:
    seen, mine, given = subject.confirmed.seen, subject.mine, f"ours {subject.name}"
    missing = subject.wanted - seen | {("ours", at, ON_STACK, 0) for at in moving(seen)} - subject.left_out
    missing |= {each for each in subject.owed(seen) if each[0] == "ours"}
    missing -= mine.behind(missing)
    met = {address for _, address, _, _ in seen & mine.whole.goals}
    reasons, told, left = [], frozenset(), missing
    for goal in sorted(missing, key=lambda goal: (goal[1] not in met, goal)):
        if len(reasons) == MOST_SHOWN or goal not in left:
            continue
        together = mine.beside(goal, left)
        told |= together
        left = missing - told & (mine.walk(subject.left_out | told).goals | missing - subject.wanted)
        place, outcome = mine.told_together(together)
        reasons.append(f"never seen in ours: {goal[1]:#010x}, {given} {subject.mark} {place} {outcome}")
    if missing > told:
        reasons.append(f"never seen in ours: {len(missing - told)} more, which most often follow from these")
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
    if outcome.startswith(ROW):
        return any((site, f"{ROW}{rank}", is_met) == (address, outcome, True) for site, rank, is_met in ranks_of(seen, False))
    if outcome.startswith((BIT, ABOVE, LAST)):
        return ("fine", address, outcome) in seen or (HIGHER, address, outcome) in seen
    if ("outcome", address, outcome == TAKEN) in seen:
        return True
    return outcome == TAKEN and any(("case", *each) in seen for each in _case_at(subject, address))


def is_meaningful(subject: Subject, address: int, outcome: str) -> bool:
    found = subject.code.instructions.get(address)
    if found is None:
        return False
    if outcome == NEVER_EQUAL:
        return address in subject.flags.feeds
    if outcome.startswith(BIT):
        return address in subject.fine
    if outcome.startswith(ABOVE):
        return address in subject.above and outcome in {name for name, _, _ in subject.above[address].names}
    if outcome.startswith(LAST):
        return (address, outcome) in subject.lasts.names()
    if outcome.startswith(ROW):
        return address in subject.tables.sites
    return found.is_conditional or outcome == TAKEN and bool(_case_at(subject, address))


def _case_at(subject: Subject, address: int) -> list[tuple[int, int]]:
    return [
        (jump.address, (address - jump.first) // 4)
        for jump in subject.code.jumps.values()
        if jump.first <= address < jump.first + 4 * jump.cases
    ]
