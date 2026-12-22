from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from enum import IntEnum

from harness.battle.model import RESISTANCE_COUNT, Battle, Fighter, Mode, Order
from harness.battle.rules.script import Until
from harness.battle.snapshot import Snapshot


class Skill(IntEnum):
    ATTACK = 0
    SPELL = 1
    SIDE_SPELL = 5
    DEATH = 29
    SIDE_DEATH = 30
    SACRIFICE = 31
    HEAL = 32
    FULL_HEAL = 34
    SIDE_HEAL = 35
    SIDE_FULL_HEAL = 36
    GIVE_HALF_MP = 37
    GIVE_ALL_MP = 38
    CHANCE_REVIVAL = 39
    REVIVAL = 40
    SIDE_REVIVAL = 41
    CURE_POISON = 42
    CURE_BODY = 43
    RAISE_ATTACK = 44
    LOWER_ATTACK = 46
    RAISE_DEFENSE = 48
    LOWER_DEFENSE = 50
    RAISE_AGILITY = 52
    LOWER_AGILITY = 54
    RAISE_WISDOM = 56
    LOWER_WISDOM = 58
    BLIND = 60
    SLEEP = 61
    STEAL_MP = 63
    SEAL_SPELLS = 64
    MIRROR = 66
    CONFUSE = 67
    SHROUD = 69
    SIDE_BARRIER = 70
    BARRIER = 71
    BREATH = 72
    ICE_BREATH = 76
    FORTIFY = 82
    WEAKEN = 83
    FLAME_STRIKE = 84
    SWEEP = 101
    RECKLESS_STRIKE = 105
    LETHAL_STRIKE = 106
    RECOIL_STRIKE = 107
    WIND = 126
    COUNTER = 147
    BRACE = 148
    BULWARK = 149
    EXPOSING_STRIKE = 150
    LIFE_FOR_LIFE = 151
    SHARED_WOUND = 152
    PARALYSE = 154
    POISON = 155
    ENVENOM = 156
    BURN_MP = 158
    STEAL_MP_DANCE = 159
    SIDE_DEATH_CRY = 161
    STUN = 162
    DODGE = 165
    WEAKEN_MORE = 168
    CLEANSE = 169
    COLLAPSE = 170
    DISPEL = 171
    DISPEL_ALL = 172
    DEEP_BREATH = 173
    PIN = 174
    SEAL_DANCES = 176
    SEAL_BREATHS = 177
    HEADWIND = 178
    WARD = 179
    INTERCEPT = 180
    PREPARE_REVIVAL = 182
    PREPARE_HEALING = 183
    CRITICAL_WARD = 187
    REGENERATE = 188
    MEMORIZE = 197
    DEFEND = 218
    LEAVE = 219
    PSYCHE_UP = 220
    PSYCHE_UP_FULLY = 222


class Trait(IntEnum):
    EVASIVE = 1
    METAL_BODY = 1 << 1
    CRITICAL_MASTER = 1 << 4
    METAL_HUNTER = 1 << 5
    SURE_HIT = 1 << 6
    RIPOSTE = 1 << 9
    POISON_ATTACK = 1 << 10
    PARALYSIS_ATTACK = 1 << 11
    HP_RECOVERY = 1 << 13
    MP_RECOVERY = 1 << 14
    LAST_STAND = 1 << 22
    MP_SAVER = 1 << 24
    MP_MISER = 1 << 25


COMMON = frozenset((Skill.ATTACK, Skill.DEFEND, Skill.PSYCHE_UP))


def tiers(tier: int) -> tuple[int, ...]:
    return (tier,) * RESISTANCE_COUNT


def fighter(*skills: int, tier: int = 1, **changes: int) -> Fighter:
    known = tuple(sorted(int(id) for id in set(skills) - COMMON))
    return replace(
        Fighter(hp=900, mp=900, skills=known, resistances=tiers(tier)), **changes
    )


def versus(own: tuple[Fighter, ...], foes: tuple[Fighter, ...], mode: Mode = Mode.ARENA,
           **changes) -> Battle:
    return Battle((own, foes), mode, **changes)


def cast(actor: int, skill: int, target: int) -> Order:
    return Order(actor, target, int(skill))


def on_self(actor: int, skill: int) -> Order:
    return cast(actor, skill, actor)


def attack(actor: int, target: int) -> Order:
    return cast(actor, Skill.ATTACK, target)


def defend(actor: int) -> Order:
    return on_self(actor, Skill.DEFEND)


def give(actor: int, item: int, target: int) -> Order:
    return Order(actor, target, item, "item")


def level(seen: Snapshot, slot: int, name: str) -> int:
    return int(seen[f"{slot}.{name}"].split(":")[0])


def turns_left(seen: Snapshot, slot: int, name: str) -> int:
    return int(seen[f"{slot}.{name}"].split(":")[1])


def holds(*wanted: tuple[int, str]) -> Callable[[Snapshot], bool]:
    return lambda seen: all(level(seen, slot, name) != 0 for slot, name in wanted)


def is_down(slot: int) -> Callable[[Snapshot], bool]:
    return lambda seen: seen[f"{slot}.alive"] == "0"


def afflict(actor: int, skill: int, target: int, name: str) -> Until:
    return Until((cast(actor, skill, target),), holds((target, name)))


def once(*orders: Order) -> Until:
    return Until(orders, lambda _: True)


def lost_hp(seen: list[Snapshot], slot: int) -> int:
    return level(seen[-2], slot, "hp") - level(seen[-1], slot, "hp")
