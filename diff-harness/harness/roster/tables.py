from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from harness.battle.skills import rows
from harness.core.driver import Driver

CHANGING_FAMILY = 8
HIGHEST_STAT = 999
TEACHES_GROUP = 0x1A
FIRST_WEAPON_CATEGORY = 2
TRAIT_COUNT = 27


class Species(NamedTuple):
    id: int
    library_number: int
    family: int
    weapon_types: int
    group: int
    ceilings: tuple[int, ...]


class Enemy(NamedTuple):
    id: int
    species: int
    level: int
    groups: tuple[int, ...]


class SkillSet(NamedTuple):
    id: int
    max_points: int
    effects: tuple[int, ...]

    @property
    def traits(self) -> frozenset[int]:
        return frozenset(code for code in self.effects if 0 < code <= TRAIT_COUNT)


class Item(NamedTuple):
    id: int
    category: int
    weapon_type: int
    field_effect: int
    taught_group: int

    @property
    def is_weapon(self) -> bool:
        return self.category >= FIRST_WEAPON_CATEGORY


class RosterTables:
    def __init__(self, ask: Callable[[str], str]):
        self.species = [
            Species(id, *row[:4], tuple(min(HIGHEST_STAT, stat) for stat in row[4:]))
            for id, row in enumerate(rows(ask("species")))
        ]
        self.enemies = [
            Enemy(id, *row[:2], row[2:]) for id, row in enumerate(rows(ask("enemies")))
        ]
        self.skill_sets = [
            SkillSet(id, row[0], row[1::2]) for id, row in enumerate(rows(ask("skillsets")))
        ]
        self.items = [Item(id, *row) for id, row in enumerate(rows(ask("items")))]
        self.taught = frozenset(
            item.taught_group for item in self.items if item.field_effect == TEACHES_GROUP
        )
        self.granted_traits = frozenset().union(*(group.traits for group in self.skill_sets))

    @classmethod
    def read(cls, driver: Driver) -> RosterTables:
        return cls(driver.ask)

    def playable(self) -> list[Species]:
        return [species for species in self.species if species.library_number]

    def owned_sheets(self) -> list[Enemy]:
        return [
            enemy for enemy in self.enemies
            if enemy.species and self.species[enemy.species].library_number
        ]

    def origins(self, species: Species) -> list[Enemy]:
        if species.family != CHANGING_FAMILY:
            return [sheet for sheet in self.owned_sheets() if sheet.species == species.id]
        return [
            sheet for sheet in self.owned_sheets()
            if self.species[sheet.species].family == CHANGING_FAMILY
        ]

    def foreign_groups(self, species: Species) -> list[int]:
        native = {species.group, *self.taught}.union(
            *(sheet.groups for sheet in self.origins(species))
        )
        return [
            group.id for group in self.skill_sets if group.max_points and group.id not in native
        ]
