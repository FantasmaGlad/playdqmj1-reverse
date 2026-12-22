from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from random import Random

from harness.roster.monsters import (
    GROUP_SLOTS,
    RATE_ROLLS,
    Arena,
    Field,
    Groups,
    Individual,
    Member,
)
from harness.roster.tables import RosterTables, Species

GENERATIONS = 15
MOST_FREE_POINTS = 999
SCOUTED_LIMIT = 50
WEAPON_MASTER = 27


class Breeder:
    def __init__(self, tables: RosterTables, field: Field, arena: Arena, random: Random):
        self._tables, self._field, self._arena = tables, field, arena
        self._random = random
        self._sheets = [
            sheet for sheet in tables.owned_sheets() if arena.can_be_scouted(sheet.id)
        ]
        self._recruits: dict[tuple[int, int], Individual] = {}
        self._weapons: dict[tuple[int, bool], list[int]] = {}

    def lineages(self, species: Species) -> Iterator[Member]:
        random = self._random
        recruitable = any(sheet.species == species.id for sheet in self._sheets)
        for generations in range(0 if recruitable else 1, GENERATIONS):
            own = self._individual(species, generations)
            if random.random() < 0.3:
                own = replace(own, base=tuple(
                    min(ceiling, stat + random.randint(0, 400))
                    for stat, ceiling in zip(own.base, species.ceilings, strict=True)
                ))
            bare = self._field.built(own)
            weapon = random.choice([0, *self.weapons(bare)])
            yield self._field.built(replace(own, weapon=weapon))

    def weapons(self, member: Member) -> list[int]:
        key = member.species, WEAPON_MASTER in member.traits
        if key not in self._weapons:
            weapons = [item for item in self._tables.items if item.is_weapon]
            models = {weapon.weapon_type: weapon.id for weapon in weapons}
            suited = {
                kind for kind, weapon in models.items() if self._field.suits(member, weapon)
            }
            self._weapons[key] = [item.id for item in weapons if item.weapon_type in suited]
        return self._weapons[key]

    def _recruit(self, species: Species | None = None) -> Individual:
        lot = [sheet for sheet in self._sheets if species is None or sheet.species == species.id]
        sheet = self._random.choice(lot)
        roll = self._random.choice(range(RATE_ROLLS))
        key = sheet.id, roll
        if key not in self._recruits:
            own_species = self._tables.species[sheet.species]
            self._recruits[key] = self._arena.recruit(sheet.id, own_species, roll)
        return self._spend(self._recruits[key])

    def _spend(self, own: Individual) -> Individual:
        groups, free = list(own.groups), own.free_points
        for index in self._random.sample(range(GROUP_SLOTS), GROUP_SLOTS):
            group, points = groups[index]
            if group:
                spent = min(free, self._tables.skill_sets[group].max_points - points)
                groups[index], free = (group, points + spent), free - spent
        return replace(own, groups=tuple(groups), free_points=free)

    def _raise(self, own: Individual, level: int) -> Individual:
        random = self._random
        start = random.randint(15, 74)
        window = random.randint(0, 5), start, start + random.randint(4, 9)
        grown = self._arena.raised(own, level, window)
        free = min(MOST_FREE_POINTS, grown.free_points)
        return self._spend(replace(grown, free_points=free))

    def _unite(self, first: Individual, second: Individual, species: Species) -> Individual:
        child, offered = self._field.unite(species, first, second)
        chosen: Groups = tuple(self._random.sample(offered, min(GROUP_SLOTS, len(offered))))
        empty = ((0, 0),) * (GROUP_SLOTS - len(chosen))
        return replace(child, groups=chosen + empty)

    def _individual(self, species: Species, generations: int) -> Individual:
        random = self._random
        own = self._recruit(species if generations == 0 else None)
        for generation in range(generations):
            own = self._raise(own, random.randint(max(10, own.level), own.limit))
            mate = self._recruit()
            mate = self._raise(mate, random.randint(max(10, mate.level), SCOUTED_LIMIT))
            last = generation == generations - 1
            born = species if last else random.choice((own.species, mate.species))
            own = self._unite(own, mate, born)
        return self._raise(own, random.randint(own.level, own.limit))
