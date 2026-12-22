from __future__ import annotations

import struct
from collections.abc import Callable, Mapping
from typing import NamedTuple

from harness.battle.skills import rows
from harness.core.driver import Driver
from harness.report import Divergence, compare

CHANGING_FAMILY = 8
HIGHEST_STAT = 999
TEACHES_GROUP = 0x1A
FIRST_WEAPON_CATEGORY = 2
TRAIT_COUNT = 27
SPECIES_TABLE, SKILL_TABLE = "EnmyKindTbl.bin", "SkillTbl.bin"
TABLE_HEADER, SPECIES_SIZE, SKILL_SET_SIZE = 8, 136, 240
LIBRARY_NUMBER, FAMILY, CEILINGS, GROUP, MAX_POINTS = 0x00, 0x04, 0x1C, 0x40, 0x02
SPECIES_FIELDS = (
    "library number", "family", "group", "max hp", "max mp", "attack", "defense", "agility",
    "wisdom",
)

Rows = list[tuple[int, ...]]


def _records(table: bytes, size: int) -> list[bytes]:
    starts = range(TABLE_HEADER, len(table) - size + 1, size)
    return [table[start : start + size] for start in starts]


def species_rows(table: bytes) -> Rows:
    return [
        (
            record[LIBRARY_NUMBER], record[FAMILY] >> 4, record[GROUP],
            *struct.unpack_from("<6H", record, CEILINGS),
        )
        for record in _records(table, SPECIES_SIZE)
    ]


def point_rows(table: bytes) -> Rows:
    records = _records(table, SKILL_SET_SIZE)
    return [struct.unpack_from("<H", record, MAX_POINTS) for record in records]


def _misread(kind: str, names: tuple[str, ...], wanted: Rows, found: Rows) -> list[Divergence]:
    def named(rows: Rows, id: int) -> dict[str, int]:
        return dict(zip(names, rows[id], strict=True)) if id < len(rows) else {}

    ids = range(max(len(wanted), len(found)))
    compared = ((id, compare(named(wanted, id), named(found, id))) for id in ids)
    return [Divergence(f"{kind}-{id}", "table", wrong) for id, wrong in compared if wrong]


class Species(NamedTuple):
    id: int
    library_number: int
    family: int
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
    def __init__(self, ask: Callable[[str], str], species: Rows, points: Rows):
        self.species_rows, self.point_rows = species, points
        self.species = [
            Species(id, *row[:3], tuple(min(HIGHEST_STAT, stat) for stat in row[3:]))
            for id, row in enumerate(species)
        ]
        self.enemies = [
            Enemy(id, *row[:2], row[2:]) for id, row in enumerate(rows(ask("enemies")))
        ]
        effects = {id: row[1::2] for id, row in enumerate(rows(ask("skillsets")))}
        self.skill_sets = [
            SkillSet(id, most, effects.get(id, ())) for id, (most,) in enumerate(points)
        ]
        self.items = [Item(id, *row) for id, row in enumerate(rows(ask("items")))]
        self.taught = frozenset(
            item.taught_group for item in self.items if item.field_effect == TEACHES_GROUP
        )
        self.granted_traits = frozenset().union(*(group.traits for group in self.skill_sets))

    @classmethod
    def read(cls, driver: Driver, tables: Mapping[str, bytes]) -> RosterTables:
        species, skill_sets = species_rows(tables[SPECIES_TABLE]), point_rows(tables[SKILL_TABLE])
        return cls(driver.ask, species, skill_sets)

    def misread(self, ask: Callable[[str], str]) -> list[Divergence]:
        points = [row[:1] for row in rows(ask("skillsets"))]
        return [
            *_misread("species", SPECIES_FIELDS, self.species_rows, rows(ask("species"))),
            *_misread("group", ("max points",), self.point_rows, points),
        ]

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
