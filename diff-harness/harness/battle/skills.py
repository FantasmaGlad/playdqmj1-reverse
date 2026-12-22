from __future__ import annotations

from typing import NamedTuple

from harness.core.driver import Driver

WHOLE_SIDE = 3
GROUP_WEAPONS = range(125, 135)
IDLE_FORMULAS = frozenset((*range(180, 189), 206, 207))


class Skill(NamedTuple):
    formula: int
    reach: int
    spread_flag: int
    side: int
    cost: int
    element: int

    @property
    def whole_side(self) -> bool:
        return self.reach & 3 == WHOLE_SIDE

    @property
    def spread(self) -> bool:
        return self.spread_flag == 1

    @property
    def is_idle(self) -> bool:
        return self.formula in IDLE_FORMULAS


class ItemRule(NamedTuple):
    formula: int
    reach: int

    @property
    def reaches_many(self) -> bool:
        return self.reach & 3 != 0

    @property
    def whole_side(self) -> bool:
        return self.reach & 3 == WHOLE_SIDE


def rows(reply: str) -> list[tuple[int, ...]]:
    return [tuple(map(int, row.split(","))) for row in reply.split()]


class Catalog:
    def __init__(self, driver: Driver):
        self.skills = [Skill(*row) for row in rows(driver.ask("skills"))]
        self.items = [ItemRule(*row) for row in rows(driver.ask("itemrules"))]
        flags = driver.ask("actions")
        self.supported_skills = [id for id in range(256) if flags[id] == "1"]
        self.supported_items = [id for id in range(len(flags) - 256) if flags[256 + id] == "1"]

    def skill(self, id: int) -> Skill:
        return self.skills[id]

    def item(self, id: int) -> ItemRule:
        return self.items[id]

    @staticmethod
    def is_group_weapon(weapon: int) -> bool:
        return weapon in GROUP_WEAPONS
