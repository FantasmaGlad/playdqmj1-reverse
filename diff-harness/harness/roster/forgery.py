from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from random import Random

from harness.roster.lineage import Breeder
from harness.roster.monsters import NEWBORN, Arena, Field, Groups, Individual, Member
from harness.roster.tables import CHANGING_FAMILY, TRAIT_COUNT, RosterTables

UNKNOWN_SPECIES, UNKNOWN_GROUPS, UNKNOWN_ITEM = 352, (193, 255), 174
MOST_SYNTHESIS = 99
EMPTY = (0, 0)

Forged = tuple[str, Member]
Range = tuple[tuple[int, ...], tuple[int, ...]]


def level_limit(synthesis: int) -> int:
    return 50 if synthesis < 5 else 75 if synthesis < 10 else MOST_SYNTHESIS


class Forger:
    def __init__(
        self, tables: RosterTables, field: Field, arena: Arena, breeder: Breeder, random: Random
    ):
        self._tables, self._field, self._arena = tables, field, arena
        self._breeder, self._random = breeder, random

    def range_of(self, member: Member, lowest: tuple[int, ...] | None) -> Range:
        species = self._tables.species[member.species]
        if lowest is None:
            changes = species.family == CHANGING_FAMILY
            base = NEWBORN if changes else self._arena.lowest_base(species, member.level)
            lowest = self._stats(member, tuple(map(min, base, species.ceilings)))
        return lowest, self._stats(member, species.ceilings)

    def _stats(self, member: Member, base: tuple[int, ...]) -> tuple[int, ...]:
        species = self._tables.species[member.species]
        own = Individual(
            species, base, member.level, synthesis=member.synthesis, groups=member.groups,
            weapon=member.weapon,
        )
        return self._field.built(own).stats

    def _rebuilt(self, member: Member, groups: Groups, **changes) -> Member:
        species = self._tables.species[member.species]
        own = Individual(species, species.ceilings, member.level, groups=groups)
        return replace(self._field.built(own), **changes)

    def forgeries(self, member: Member, bounds: Range) -> Iterator[Forged]:
        yield from self._identities(member)
        yield from self._groups(member)
        yield from self._origins(member)
        yield from self._traits(member)
        yield from self._weapons(member)
        for index, (low, high) in enumerate(zip(*bounds, strict=True)):
            for value in (high + 1, low - 1):
                if value >= 0:
                    stats = list(member.stats)
                    stats[index] = value
                    yield "stats", member.changed(stats=tuple(stats))

    def _identities(self, member: Member) -> Iterator[Forged]:
        nameless = [one.id for one in self._tables.species[1:] if not one.library_number]
        for species in (self._random.choice(nameless), UNKNOWN_SPECIES, 0):
            yield "species", member.changed(species=species)
        yield "synthesis", member.changed(synthesis=MOST_SYNTHESIS + 1)
        for level in (0, level_limit(member.synthesis) + 1):
            yield "level", member.changed(level=level)

    def _groups(self, member: Member) -> Iterator[Forged]:
        first, *others = member.groups
        for unknown in UNKNOWN_GROUPS:
            yield "groups", member.changed(groups=(first, (unknown, 0), EMPTY))
        yield "groups", member.changed(groups=(first, first, EMPTY))
        yield "groups", member.changed(groups=(EMPTY, first, EMPTY))
        if member.synthesis:
            yield "groups", member.changed(groups=(EMPTY,) * 3)
        most = self._tables.skill_sets[first[0]].max_points
        yield "points", member.changed(groups=((first[0], most + 1), *others))
        yield "points", member.changed(groups=(first, (0, 1), EMPTY))

    def _origins(self, member: Member) -> Iterator[Forged]:
        species = self._tables.species[member.species]
        foreign = self._random.choice(self._tables.foreign_groups(species))
        yield "origin", self._rebuilt(member, ((foreign, 0), EMPTY, EMPTY), level=50)
        young = min(sheet.level for sheet in self._tables.origins(species)) - 1
        if young > 0:
            yield "origin", self._rebuilt(member, ((species.group, 0), EMPTY, EMPTY), level=young)

    def _traits(self, member: Member) -> Iterator[Forged]:
        lingering = self._tables.granted_traits
        forbidden = [
            number for number in range(1, TRAIT_COUNT + 1)
            if number not in member.traits and not (member.synthesis and number in lingering)
        ]
        yield "traits", member.changed(traits=member.traits | {self._random.choice(forbidden)})
        if not member.synthesis:
            added = self._random.choice(sorted(lingering - member.traits))
            yield "traits", member.changed(traits=member.traits | {added})
        for number in sorted(member.traits):
            yield "traits", member.changed(traits=member.traits - {number})

    def _weapons(self, member: Member) -> Iterator[Forged]:
        suited = set(self._breeder.weapons(member))
        refused = [item.id for item in self._tables.items[1:] if item.id not in suited]
        for weapon in (self._random.choice(refused), UNKNOWN_ITEM):
            yield "weapon", member.changed(weapon=weapon)
