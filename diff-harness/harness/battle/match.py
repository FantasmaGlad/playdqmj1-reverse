from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from typing import NamedTuple

from harness.battle.image import BattleImage
from harness.battle.model import ATTACK, Battle, Mode, Order, complete, seed_words
from harness.battle.skills import Catalog
from harness.battle.stage import NoTarget, Stage, Verdict
from harness.core.driver import Driver
from harness.report import Difference, Divergence, compare

LOWEST_WIT, NO_TARGET = "lowest_wit_only", "no_target"
CHOICE_LOWEST_WIT, CHOICE_NO_TARGET = "choice_lowest_wit_only", "choice_no_target"
SOMETIMES_UNSEEN = frozenset(("stock1", "winner"))


class Departure(NamedTuple):
    fallback: str
    differences: tuple[Difference, ...]


def _aimless(error: NoTarget) -> tuple[Difference, ...]:
    return (Difference("target", str(error), "a fighter"),)


class Match:
    def __init__(
        self, stage: Stage, driver: Driver, catalog: Catalog, tables: Mapping[str, bytes]
    ):
        self.tables = tables
        self.stage = stage
        self.driver = driver
        self.catalog = catalog
        self.counts: Counter[str] = Counter()
        self.longest_log = 0
        self._departures: list[Departure] = []
        self._kept = stage.save()
        self.seen: Mapping[str, str] = {}
        self._mode = Mode.ARENA

    @classmethod
    def prepare(
        cls, image: BattleImage, driver: Driver, tables: Mapping[str, bytes] | None = None
    ) -> Match:
        replaced = tables or {}
        for name, table in replaced.items():
            driver.replace_table(name, table)
        catalog = Catalog(driver)
        whole = BattleImage(image.arm9, image.overlay, {**image.tables, **replaced})
        return cls(Stage(whole, catalog), driver, catalog, whole.tables)

    def replace_tables(self, tables: Mapping[str, bytes]) -> None:
        whole = {**self.tables, **tables}
        for name, table in whole.items():
            self.driver.replace_table(name, table)
        self.catalog = Catalog(self.driver)
        self.stage.use(whole, self.catalog)

    def start(self, battle: Battle) -> None:
        self._mode, self._departures = battle.mode, []
        self.stage.start(battle)
        self.driver.ask(battle.request())
        self.seen = self.stage.observe()

    def seed(self, seed: tuple[int, int]) -> None:
        self.stage.seed(seed)
        self.driver.ask(f"seed {seed_words(self._mode, seed)}")

    def keep(self) -> None:
        self._kept = self.stage.save()
        self.driver.ask("keep")

    def rewind(self) -> None:
        self.stage.restore(self._kept)
        self.driver.ask("rewind")

    def play(self, *orders: Order) -> tuple[Difference, ...]:
        before = self.stage.save()
        reply = self.driver.fields(f"turn {' '.join(order.request() for order in orders)}")
        self.longest_log = max(self.longest_log, int(reply.pop("events")))
        differences: tuple[Difference, ...] = ()
        if departure := self._departure(orders, reply):
            self.stage.restore(before)
            self.stage.play(orders, dull=True)
            self.seen = self.stage.observe()
            differences = self._compare(reply)
            if not differences:
                self._departures.append(departure)
        self.counts["turns"] += 1
        self.counts["actions"] += len(self.stage.deeds.performed)
        return differences

    def _departure(self, orders: tuple[Order, ...], reply: Mapping[str, str]) -> Departure | None:
        try:
            self.stage.play(orders)
        except NoTarget as error:
            return Departure(NO_TARGET, _aimless(error))
        self.seen = self.stage.observe()
        differences = self._compare(reply)
        return Departure(LOWEST_WIT, differences) if differences else None

    def departed(self, case: str, place: str) -> list[Divergence]:
        departures, self._departures = self._departures, []
        return [Divergence(case, place, one.differences, one.fallback) for one in departures]

    def _compare(self, reply: Mapping[str, str]) -> tuple[Difference, ...]:
        kept = self.seen.keys() | (reply.keys() - SOMETIMES_UNSEEN)
        return compare(self.seen, {name: reply[name] for name in reply if name in kept})

    def scout(
        self, target: int, rate: int, owned: int, seed: tuple[int, int]
    ) -> tuple[Difference, ...]:
        party, foes = map(self.stage.standing_members, (1 - (target >> 2), target >> 2))
        orders = complete((Order(slot, target, ATTACK) for slot in party), (*party, *foes))
        self.stage.plan_scouting(orders, target, rate, owned)
        self.seed(seed)
        self.seen = self.stage.scout()
        called = " ".join(str(slot) for slot, *_ in self.stage.lineup if slot in party)
        return compare(self.seen, self.driver.fields(f"scout {target} {rate} {owned} {called}"))

    def judge(self, slot: int, tactic: int) -> tuple[Difference, ...]:
        reply = self.driver.fields(f"choose {slot} {tactic} 0")
        reply["score"] = str(max(int(reply["score"]), -1))
        before = self.stage.save()
        differences: tuple[Difference, ...] = ()
        if departure := self._choice_departure(slot, tactic, reply):
            self.stage.restore(before)
            differences = self._compare_choice(self.stage.choose(slot, tactic, dull=True), reply)
            if not differences:
                self._departures.append(departure)
        return differences

    def _choice_departure(
        self, slot: int, tactic: int, reply: Mapping[str, str]
    ) -> Departure | None:
        try:
            differences = self._compare_choice(self.stage.choose(slot, tactic), reply)
        except NoTarget as error:
            return Departure(CHOICE_NO_TARGET, _aimless(error))
        return Departure(CHOICE_LOWEST_WIT, differences) if differences else None

    def _compare_choice(
        self, verdict: Verdict, reply: Mapping[str, str]
    ) -> tuple[Difference, ...]:
        return self._compare_verdict(verdict, max(verdict.score, -1), reply)

    def judge_skill(
        self, slot: int, tactic: int, instinct: int, skill: int
    ) -> tuple[Difference, ...]:
        reply = self.driver.fields(f"score {slot} {tactic} {instinct} {skill}")
        verdict = self.stage.score(slot, tactic, instinct, skill)
        return self._compare_verdict(verdict, verdict.score, reply)

    @staticmethod
    def _compare_verdict(
        verdict: Verdict, score: int, reply: Mapping[str, str]
    ) -> tuple[Difference, ...]:
        expected = {"skill": verdict.skill, "score": score, "missing": 0, **verdict.generators}
        if verdict.target is not None:
            expected["target"] = verdict.target
        return compare({name: str(value) for name, value in expected.items()}, reply)

    def events(self) -> str:
        return self.driver.ask("events")
