from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from itertools import chain

from harness.arm.machine import ArmFault
from harness.battle.match import Match
from harness.battle.minds import ConditionMeter, reached_conditions
from harness.battle.model import Battle, Order, complete
from harness.battle.snapshot import Snapshot
from harness.core.driver import DriverFault
from harness.report import Difference, Divergence, Outcome, fault

Turn = tuple[Order, ...]
Question = tuple[int, int, int]
SETUP_SEEDS = 600


@dataclass(frozen=True)
class Until:
    turn: Turn
    reached: Callable[[Snapshot], bool]


@dataclass(frozen=True)
class Case:
    battle: Battle
    turns: tuple[Turn, ...] = ()
    seeds: int = 12
    setup: tuple[Until, ...] = ()
    witness: Callable[[list[Snapshot]], Iterable[str]] = lambda _: ()
    tables: Mapping[str, bytes] = field(default_factory=dict)
    questions: tuple[Question, ...] = ()


@dataclass(frozen=True)
class Rule:
    name: str
    cases: Callable[[Match], Iterator[Case]]
    witnesses: tuple[str, ...]
    meters_conditions: bool = False


class Stopped(Exception):
    pass


def seed(index: int) -> tuple[int, int]:
    return index + 3, (0x12345678 + index * 0x9E3779B1) & 0xFFFFFFFF


class Performance:
    def __init__(self, match: Match, rule: Rule, only: int | None, narrate):
        self._match = match
        self._rule = rule
        self._only = only
        self._narrate = narrate
        self._tables: Mapping[str, bytes] = {}
        self._played = 0
        self._witnessed: Counter[str] = Counter()
        self.outcome = Outcome()

    def run(self) -> Outcome:
        self._match.counts.clear()
        meter = ConditionMeter(self._match) if self._rule.meters_conditions else None
        try:
            for case in self._rule.cases(self._match):
                self._use(case.tables)
                self._perform(case)
        except Stopped:
            pass
        except (ArmFault, DriverFault) as error:
            self._record(fault(self._name(), "turn", error))
        self._use({})
        measured = meter.collect() if meter else {}
        self._witnessed.update(measured)
        if self._only is None:
            reached = reached_conditions(self._match) if measured else ()
            due = (name for name in measured if int(name.split()[1]) in reached)
            self._check_witnesses((*self._rule.witnesses, *due))
        self.outcome.counts["rules"] += 1
        self.outcome.counts["turns"] += self._compared()
        return self.outcome

    def _compared(self) -> int:
        return self._played if self._only is None else int(0 < self._only <= self._played)

    def _name(self) -> str:
        return f"{self._rule.name}:{self._played}"

    def _record(self, divergence: Divergence) -> None:
        if self._only is None or divergence.case == f"{self._rule.name}:{self._only}":
            self.outcome.divergences.append(divergence)

    def _use(self, tables: Mapping[str, bytes]) -> None:
        if tables is not self._tables:
            self._match.replace_tables(tables)
            self._tables = tables

    def _check_witnesses(self, names: tuple[str, ...]) -> None:
        if not self._played:
            nothing = Difference("turns", "at least one", "none")
            self._record(Divergence(self._rule.name, "rule", (nothing,)))
        for name in names:
            if not self._witnessed[name]:
                never = Difference(name, "at least once", "never")
                self._record(Divergence(self._rule.name, "witness", (never,)))

    def _play(self, turn: Turn) -> bool:
        self._played += 1
        differences = self._match.play(*turn)
        if self._played == self._only:
            self._narrate(f"{'; '.join(order.request() for order in turn)}\n{self._match.events()}")
        return self._settle("turn", differences)

    def _ask(self, question: Question) -> bool:
        self._played += 1
        slot, tactic, skill = question
        place = f"score of slot {slot}, tactic {tactic}, skill {skill}"
        return self._settle(place, self._match.judge_skill(slot, tactic, skill))

    def _settle(self, place: str, differences: tuple[Difference, ...]) -> bool:
        if differences:
            self._record(Divergence(self._name(), place, differences))
        if self._played == self._only:
            raise Stopped
        return not differences

    def _perform(self, case: Case) -> None:
        match = self._match
        match.start(case.battle)
        for step in case.setup:
            self._reach(step)
        match.keep()
        for index, question in enumerate(case.questions):
            match.rewind()
            match.seed(seed(index))
            self._ask(question)
        for index in range(case.seeds if case.turns else 0):
            match.rewind()
            match.seed(seed(index))
            seen = [match.stage.observe()]
            for turn in case.turns:
                able = self._able(turn)
                if not able:
                    break
                if not self._play(able):
                    return
                seen.append(match.seen)
            self._witnessed.update(case.witness(seen))

    def _able(self, turn: Turn) -> Turn:
        stage = self._match.stage
        sides = stage.standing_members(0), stage.standing_members(1)
        if not all(sides):
            return ()
        able = (order for order in turn if order.kind == "item" or stage.is_up(order.actor))
        return complete(able, chain(*sides))

    def _reach(self, step: Until) -> None:
        self._match.keep()
        for index in range(SETUP_SEEDS):
            self._match.rewind()
            self._match.seed(seed(index))
            if not self._play(self._able(step.turn)):
                raise Stopped
            if step.reached(self._match.seen):
                return
        raise ArmFault(f"{SETUP_SEEDS} seeds never reach the state the rule starts from")


def perform(match: Match, rule: Rule, only: int | None = None, narrate=lambda _: None) -> Outcome:
    return Performance(match, rule, only, narrate).run()
