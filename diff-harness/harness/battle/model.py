from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from enum import IntEnum

RESISTANCE_COUNT = 28
MEMBER_SLOTS = (0, 1, 2, 4, 5, 6)
ITEM_SLOTS = (3, 7)
INSTINCTS, WITS = 3, 5
SCRIPT_ACTIONS, SCRIPT_PATTERNS = 6, 7
IDLE_SEED = (0, 0)
ATTACK, PSYCHE_UP = 0, 220


class Mode(IntEnum):
    SOLO = 0x00
    ARENA = 0x02
    WIFI_A = 0x40
    WIFI_B = 0x41
    WIFI_SYNCED = 0x80

    @property
    def synced(self) -> bool:
        return self >= Mode.WIFI_A


@dataclass(frozen=True)
class Fighter:
    level: int = 20
    hp: int = 400
    mp: int = 200
    attack: int = 200
    defense: int = 100
    agility: int = 100
    wisdom: int = 200
    family: int = 5
    weapon: int = 0
    traits: int = 0
    resistances: tuple[int, ...] = (1,) * RESISTANCE_COUNT
    skills: tuple[int, ...] = ()
    instinct: int = 0
    pattern: int = 0
    actions: tuple[int, ...] = (0,) * SCRIPT_ACTIONS

    def request(self, side: int) -> str:
        numbers = (
            side, self.level, self.hp, self.mp, self.attack, self.defense, self.agility,
            self.wisdom, self.family, self.weapon, self.traits, self.instinct,
            self.pattern, *self.actions,
            *self.resistances, *self.skills,
        )
        return f"fighter {' '.join(map(str, numbers))}"


@dataclass(frozen=True)
class Order:
    actor: int
    target: int
    id: int
    kind: str = "skill"

    def request(self) -> str:
        return f"{self.actor} {self.target} {self.kind} {self.id}"


@dataclass(frozen=True)
class Battle:
    teams: tuple[tuple[Fighter, ...], tuple[Fighter, ...]]
    mode: Mode = Mode.ARENA
    seed: tuple[int, int] = (7, 0x12345678)
    items: tuple[Mapping[int, int], Mapping[int, int]] = field(default_factory=lambda: ({}, {}))

    def request(self) -> str:
        parts = [f"battle {int(self.mode)} {seed_words(self.mode, self.seed)}"]
        for side, team in enumerate(self.teams):
            parts += [fighter.request(side) for fighter in team]
        for side, stock in enumerate(self.items):
            parts += [f"item {side} {item} {count}" for item, count in sorted(stock.items())]
        return ";".join(parts)

    def fighters(self) -> dict[int, Fighter]:
        return {
            side * 4 + member: fighter
            for side, team in enumerate(self.teams)
            for member, fighter in enumerate(team)
        }


def complete(orders: Iterable[Order], standing: Iterable[int]) -> tuple[Order, ...]:
    given = {order.actor: order for order in orders}
    idle = {slot: Order(slot, slot, PSYCHE_UP) for slot in standing if slot not in given}
    return (*given.values(), *idle.values())


def seeds(mode: Mode, seed: tuple[int, int]) -> tuple[tuple[int, int], tuple[int, int]]:
    return (IDLE_SEED, seed) if mode.synced else (seed, IDLE_SEED)


def seed_words(mode: Mode, seed: tuple[int, int]) -> str:
    solo, synced = seeds(mode, seed)
    return " ".join(map(str, (*solo, *synced)))
