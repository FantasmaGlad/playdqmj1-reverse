from __future__ import annotations

from collections.abc import Iterable

from harness.arm.machine import ArmFault
from harness.roster.monsters import NEWBORN, RATE_ROLLS, Arena, Field, Individual, Member
from harness.roster.tables import CHANGING_FAMILY, Enemy, RosterTables, Species

Stats = tuple[int, ...]


def least(lines: Iterable[Stats]) -> Stats:
    return tuple(map(min, zip(*lines, strict=True)))


class Floor:
    def __init__(self, tables: RosterTables, field: Field, arena: Arena):
        self._tables, self._field, self._arena = tables, field, arena

    def base(self, member: Member) -> Stats:
        species = self._tables.species[member.species]
        if species.family == CHANGING_FAMILY:
            return NEWBORN
        if member.synthesis:
            return self._arena.lowest_base(species, member.level)
        raised = [
            self._raised(species, start, sheet.level, member.level)
            for sheet in self._tables.origins(species) if sheet.level <= member.level
            for start in self._starts(sheet, species)
        ]
        if not raised:
            raise ArmFault(f"species {species.id} has no origin at level {member.level}")
        return least(raised)

    def _starts(self, sheet: Enemy, species: Species) -> Iterable[Stats]:
        yield self._field.given_base(sheet.id, species)
        rolls = range(RATE_ROLLS)
        yield least(self._field.gift_base(sheet.id, species, roll) for roll in rolls)
        if self._arena.can_be_scouted(sheet.id):
            yield least(self._arena.recruit(sheet.id, species, roll).base for roll in rolls)

    def _raised(self, species: Species, start: Stats, first: int, level: int) -> Stats:
        newcomer = Individual(species, least((start, species.ceilings)), first)
        return least((self._arena.slowly_raised(newcomer, level).base, species.ceilings))
