from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence

from harness.battle.image import BattleImage
from harness.battle.model import ATTACK, Battle, Mode, Order, complete, seed_words
from harness.battle.skills import Catalog
from harness.battle.stage import Stage
from harness.battle.thinking import Verdict
from harness.core.driver import Driver
from harness.report import Difference, compare

WEIGHED = frozenset((304,))
SOMETIMES_UNSEEN = frozenset(("stock1", "winner"))
STRAYS = "no_target"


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
        self._mode = battle.mode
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
        reply = self.driver.fields(f"turn {' '.join(order.request() for order in orders)}")
        self.longest_log = max(self.longest_log, int(reply.pop("events")))
        self.stage.play(orders)
        self.seen = self.stage.observe()
        self.counts["turns"] += 1
        self.counts["actions"] += len(self.stage.deeds.performed)
        self.counts[STRAYS] += self.stage.strays
        return self._compare(reply)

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
        reply = self.driver.fields(f"choose {slot} {tactic}")
        reply["score"] = str(max(int(reply["score"]), -1))
        verdict = self.stage.choose(slot, tactic)
        self.counts[STRAYS] += self.stage.strays
        return self._compare_verdict(verdict, max(verdict.score, -1), reply)

    def aim(self, slot: int, skills: Sequence[int]) -> tuple[Difference, ...]:
        before = self.stage.save()
        reply = self.driver.ask(f"aim {slot} {' '.join(map(str, skills))}").split()
        expected = {}
        for skill in skills:
            self.stage.restore(before)
            expected[f"aim {skill}"] = f"{self.stage.aim(slot, skill)}:{self.stage.draws()}"
            self.counts[STRAYS] += self.stage.strays
            self.counts[f"routine {self.stage.aimed_by}"] += 1
        self.stage.restore(before)
        return compare(expected, dict(zip(expected, reply, strict=True)))

    def weigh(self, slot: int, tactic: int, skill: int) -> tuple[Difference, ...]:
        reply = self.driver.fields(f"verdicts {slot} {tactic} {skill}")
        reply = {name: told for name, told in reply.items() if int(name) not in WEIGHED}
        before, drawn = self.stage.save(), self.stage.draws()
        expected = {}
        for name in reply:
            holds = self.stage.holds(slot, tactic, skill, int(name))
            expected[name] = f"{int(holds)}:{self.stage.draws() - drawn}"
            self.stage.restore(before)
        return compare(expected, reply)

    def judge_skill(self, slot: int, tactic: int, skill: int) -> tuple[Difference, ...]:
        reply = self.driver.fields(f"score {slot} {tactic} {skill}")
        verdict = self.stage.score(slot, tactic, skill)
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
