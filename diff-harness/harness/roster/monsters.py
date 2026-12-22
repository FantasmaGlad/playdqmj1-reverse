from __future__ import annotations

import struct
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace

from harness.arm import silence
from harness.arm.addresses import (
    BATTLE_SIZE,
    COMBATANT_SIZE,
    MONSTER_SIZE,
    Battle,
    Combatant,
    Data,
    Memory,
    Monster,
    Pointer,
    Routine,
)
from harness.arm.machine import ArmFault, Machine
from harness.roster.tables import TRAIT_COUNT, Species

TABLE_POINTERS = {
    "EnmyKindTbl.bin": (Pointer.SPECIES, 8),
    "SkillTbl.bin": (Pointer.SKILL_SETS, 8),
    "ItemTbl.bin": (Pointer.BATTLE_ITEMS, 8),
    "BtlEnmyPrm.bin": (Pointer.ENEMIES, 8),
    "AbilityTbl.bin": (Pointer.GROWTH, 0),
    "ExperienceTbl.bin": (Pointer.EXPERIENCE, 0),
    "SkillPointTbl.bin": (Pointer.SKILL_POINTS, 0),
    "TokugiDataTbl.bin": (Pointer.TOKUGI, 0),
}
STATS = (
    Monster.MAX_HP, Monster.MAX_MP, Monster.ATTACK, Monster.DEFENSE, Monster.AGILITY,
    Monster.WISDOM,
)
SHOWN_RESISTANCES = 28
KNOWN_SKILLS = 30
GROUP_SLOTS = 3
FIRST_LEVEL, FIRST_LIMIT = 1, 50
ENOUGH_EXPERIENCE = 9_999_999
NEVER = 200
NEWBORN = (1, 0, 0, 0, 0, 0)
SCOUTED_SLOT = 4
RATE_ROLLS = 20
OFFER_STRIDE = 4
NO_CHOICE = 0xFF

Groups = tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Member:
    species: int
    level: int
    synthesis: int
    groups: Groups
    weapon: int
    traits: frozenset[int]
    stats: tuple[int, ...]
    resistances: tuple[int, ...]
    skills: tuple[int, ...]

    @property
    def trait_bits(self) -> int:
        return sum(1 << (number - 1) for number in self.traits)

    def changed(self, **fields) -> Member:
        return replace(self, **fields)

    def request(self) -> str:
        groups = (number for pair in self.groups for number in pair)
        numbers = (
            self.species, self.level, self.synthesis, *groups, self.weapon, self.trait_bits,
            *self.stats,
        )
        return " ".join(map(str, numbers))


@dataclass(frozen=True)
class Individual:
    species: Species
    base: tuple[int, ...]
    level: int
    limit: int = FIRST_LIMIT
    synthesis: int = 0
    free_points: int = 0
    groups: Groups = ((0, 0),) * GROUP_SLOTS
    parents: tuple[int, int] = (0, 0)
    weapon: int = 0


@dataclass(frozen=True)
class RosterImage:
    arm9: bytes
    field_overlay: bytes
    battle_overlay: bytes
    tables: Mapping[str, bytes]


def _machine(image: RosterImage, overlay: bytes) -> Machine:
    machine = Machine()
    machine.write(Memory.MAIN, image.arm9)
    machine.write(Memory.OVERLAY, overlay)
    address = int(Memory.TABLES)
    for name, (pointer, skipped) in TABLE_POINTERS.items():
        machine.write(address, image.tables[name])
        machine.w32(pointer, address + skipped)
        address += (len(image.tables[name]) + 0xFFF) & ~0xFFF
    return machine


class _Records:
    def __init__(self, machine: Machine, rate_draw: int):
        self.machine = machine
        self._rate: tuple[int, int] | None = None
        machine.on_execute(rate_draw, self._on_rate_draw)
        self._rolls: dict[int, tuple[int, int]] = {}
        self._next_value = 0
        self._newborns: dict[int, bytes] = {}

    def rolling(self, roll: int) -> tuple[int, int]:
        while roll not in self._rolls:
            seed = 0, self._next_value
            self._next_value += 1
            self.seed(seed)
            self._rolls.setdefault(self.machine.call(Routine.BATTLE_DRAW) % RATE_ROLLS, seed)
        return self._rolls[roll]

    def _on_rate_draw(self) -> None:
        if self._rate is not None:
            self.seed(self._rate)
            self._rate = None

    @contextmanager
    def rated(self, roll: int) -> Iterator[tuple[int, int]]:
        self._rate = seed = self.rolling(roll)
        try:
            yield seed
        finally:
            unused, self._rate = self._rate is not None, None
        if unused:
            raise ArmFault(f"the rate {roll} was never drawn")

    @staticmethod
    def address(index: int = 0) -> int:
        return Data.MONSTERS + index * MONSTER_SIZE

    def seed(self, seed: tuple[int, int]) -> None:
        self.machine.write_words(Data.SOLO_GENERATOR, seed)

    def clear(self, index: int = 0) -> int:
        self.machine.write(self.address(index), bytes(MONSTER_SIZE))
        return self.address(index)

    def birth(self, species: int, index: int = 0) -> int:
        record = self.address(index)
        if species not in self._newborns:
            self._newborns[species] = self._first_birth(species)
        self.machine.write(record, self._newborns[species])
        return record

    def _first_birth(self, species: int) -> bytes:
        record = self.clear()
        self.machine.w16(record + Monster.SPECIES, species)
        self.machine.w8(record + Monster.LEVEL, FIRST_LEVEL)
        self.machine.w8(record + Monster.LEVEL_LIMIT, FIRST_LIMIT)
        self.machine.call(Routine.MONSTER_BIRTH, record)
        return self.machine.read(record, MONSTER_SIZE)

    def place(self, own: Individual, index: int = 0) -> int:
        record = self.birth(own.species.id, index)
        machine = self.machine
        machine.write(record + Monster.BASE_STATS, struct.pack("<6H", *own.base))
        machine.write(record + Monster.SKILL_GROUPS, bytes(group for group, _ in own.groups))
        machine.write(record + Monster.SKILL_POINTS, bytes(points for _, points in own.groups))
        machine.w16(record + Monster.FREE_POINTS, own.free_points)
        machine.w16(record + Monster.FIRST_PARENT, own.parents[0])
        machine.w16(record + Monster.SECOND_PARENT, own.parents[1])
        for name, value in (
            (Monster.LEVEL, own.level), (Monster.LEVEL_LIMIT, own.limit),
            (Monster.SYNTHESIS, own.synthesis), (Monster.WEAPON, own.weapon),
        ):
            machine.w8(record + name, value)
        return record

    def refresh(self, record: int) -> None:
        self.machine.call(Routine.MONSTER_REFRESH, record)

    def member(self, record: int, synthesis: int | None = None) -> Member:
        raw = self.machine.read(record, MONSTER_SIZE)
        bits = int.from_bytes(raw[Monster.TRAITS : Monster.TRAITS + 4], "little")
        groups = raw[Monster.SKILL_GROUPS : Monster.SKILL_GROUPS + GROUP_SLOTS]
        points = raw[Monster.SKILL_POINTS : Monster.SKILL_POINTS + GROUP_SLOTS]
        known = raw[Monster.SKILLS : Monster.SKILLS + KNOWN_SKILLS]
        tiers = raw[Monster.RESISTANCES : Monster.RESISTANCES + SHOWN_RESISTANCES]
        return Member(
            species=_half(raw, Monster.SPECIES),
            level=raw[Monster.LEVEL],
            synthesis=raw[Monster.SYNTHESIS] if synthesis is None else synthesis,
            groups=tuple(zip(groups, points, strict=True)),
            weapon=raw[Monster.WEAPON],
            traits=frozenset(n for n in range(1, TRAIT_COUNT + 1) if bits >> (n - 1) & 1),
            stats=tuple(_half(raw, name) for name in STATS),
            resistances=tuple(tiers),
            skills=tuple(sorted(set(known) - {0})),
        )

    def individual(self, record: int, species: Species) -> Individual:
        raw = self.machine.read(record, MONSTER_SIZE)
        member = self.member(record)
        return Individual(
            species=species, base=struct.unpack_from("<6H", raw, Monster.BASE_STATS),
            level=raw[Monster.LEVEL], limit=raw[Monster.LEVEL_LIMIT],
            synthesis=raw[Monster.SYNTHESIS], free_points=_half(raw, Monster.FREE_POINTS),
            groups=member.groups,
        )


def _half(raw: bytes, offset: int) -> int:
    return int.from_bytes(raw[offset : offset + 2], "little")


class Field(_Records):
    def __init__(self, image: RosterImage):
        super().__init__(_machine(image, image.field_overlay), Routine.MONSTER_GIFT_RATE)
        silence.silence(self.machine, silence.FIELD)

    def built(self, own: Individual) -> Member:
        record = self.place(own)
        self.refresh(record)
        return self.member(record)

    def gift(self, sheet: int, seed: tuple[int, int]) -> Member:
        self.seed(seed)
        record = self.clear()
        self.machine.call(Routine.MONSTER_GIFT, record, sheet)
        return self.member(record)

    def rolled_gift(self, sheet: int, roll: int) -> Member:
        with self.rated(roll) as seed:
            return self.gift(sheet, seed)

    def gift_base(self, sheet: int, species: Species, roll: int) -> tuple[int, ...]:
        self.rolled_gift(sheet, roll)
        return self.individual(self.address(), species).base

    def given_base(self, sheet: int, species: Species) -> tuple[int, ...]:
        self.story_gift(sheet)
        return self.individual(self.address(), species).base

    def story_gift(self, number: int) -> Member:
        record = self.clear()
        self.machine.call(Routine.MONSTER_STORY_GIFT, record, number)
        return self.member(record)

    def armed(self, record: int, weapon: int, synthesis: int) -> Member:
        self.machine.w8(record + Monster.WEAPON, weapon)
        self.refresh(record)
        return self.member(record, synthesis)

    def suits(self, member: Member, item: int) -> bool:
        record = self.birth(member.species, 1)
        self.machine.w32(record + Monster.TRAITS, member.trait_bits)
        return bool(self.machine.call(Routine.WEAPON_SUITS, record, item))

    def unite(
        self, species: Species, first: Individual, second: Individual
    ) -> tuple[Individual, list[tuple[int, int]]]:
        parents = self.place(first, 0), self.place(second, 1)
        self.machine.call(Routine.SYNTHESIS_GROUPS, species.id, *parents)
        count = self.machine.r8(Data.OFFERED_COUNT)
        raw = self.machine.read(Data.OFFERED_GROUPS, OFFER_STRIDE * count)
        offers = [struct.unpack_from("<HB", raw, OFFER_STRIDE * index) for index in range(count)]
        self.machine.call(Routine.SYNTHESIS_CHILD, species.id, *parents)
        born = self.individual(Data.CHILD, species)
        return replace(born, parents=(first.species.id, second.species.id)), offers

    def second_choice(
        self, species: Species, first: tuple[int, int], second: tuple[int, int]
    ) -> int:
        record = self.birth(species.id)
        self.machine.write(Data.OFFERED_GROUPS, bytes(OFFER_STRIDE * 32))
        for index, offer in enumerate((first, second)):
            self.machine.write(
                Data.OFFERED_GROUPS + OFFER_STRIDE * index, struct.pack("<HB", *offer)
            )
        self._confirm(0)
        self.machine.call(Routine.CANCEL_GROUPS)
        self._confirm(1)
        return record

    def _confirm(self, offer: int) -> None:
        self.machine.write(Memory.SCRATCH, bytes((offer, NO_CHOICE, NO_CHOICE)))
        self.machine.call(Routine.CONFIRM_GROUPS, Memory.SCRATCH)


class Arena(_Records):
    def __init__(self, image: RosterImage):
        super().__init__(_machine(image, image.battle_overlay), Routine.SCOUTED_MONSTER_RATE)
        self.machine.w32(Pointer.BATTLE_ENEMIES, self.machine.r32(Pointer.ENEMIES))

    def _load(self, sheet: int) -> int:
        combatant = Data.COMBATANTS + SCOUTED_SLOT * COMBATANT_SIZE
        self.machine.write(Data.BATTLE, bytes(BATTLE_SIZE))
        self.machine.w8(Data.BATTLE + Battle.SCOUTED_SLOT, SCOUTED_SLOT)
        self.machine.write(combatant, bytes(COMBATANT_SIZE))
        self.machine.call(Routine.LOAD_ENEMY, SCOUTED_SLOT, sheet)
        return combatant

    def can_be_scouted(self, sheet: int) -> bool:
        return self.machine.r8(self._load(sheet) + Combatant.SCOUT_RATE) != 0

    def _scout(self, sheet: int, seed: tuple[int, int]) -> None:
        self.seed(seed)
        self._load(sheet)
        self.machine.call(Routine.SCOUTED_MONSTER)

    def scouted(self, sheet: int, seed: tuple[int, int]) -> Member:
        self._scout(sheet, seed)
        self.refresh(Data.SCOUTED)
        return self.member(Data.SCOUTED)

    def recruit(self, sheet: int, species: Species, roll: int) -> Individual:
        with self.rated(roll) as seed:
            self._scout(sheet, seed)
        return self.individual(Data.SCOUTED, species)

    def raised(self, own: Individual, level: int, window: tuple[int, int, int]) -> Individual:
        if level <= own.level:
            return own
        record = self.place(replace(own, limit=level))
        self.machine.w32(record + Monster.EXPERIENCE, ENOUGH_EXPERIENCE)
        self.machine.write(record + Monster.GROWTH_WINDOW, bytes(window))
        self.machine.write(Data.BATTLE, bytes(BATTLE_SIZE))
        self.machine.call(Routine.LEVEL_UP, 0)
        gained = self.machine.read(Data.BATTLE + Battle.LEVELS_GAINED, 16)
        stats = struct.unpack_from("<6H", gained, Battle.STATS_GAINED - Battle.LEVELS_GAINED)
        points = _half(gained, Battle.POINTS_GAINED - Battle.LEVELS_GAINED)
        return replace(
            own,
            base=tuple(base + gain for base, gain in zip(own.base, stats, strict=True)),
            level=own.level + gained[0],
            free_points=own.free_points + points,
        )

    def lowest_base(self, species: Species, level: int) -> tuple[int, ...]:
        return self.slowly_raised(Individual(species, NEWBORN, FIRST_LEVEL), level).base

    def slowly_raised(self, own: Individual, level: int) -> Individual:
        return self.raised(own, level, (0, NEVER, NEVER))
