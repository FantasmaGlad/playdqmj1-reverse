from __future__ import annotations

from typing import NamedTuple

from harness.arm.addresses import COMBATANT_SIZE, Battle, Combatant, Data, Player, Routine
from harness.arm.machine import Machine
from harness.battle import snapshot

SCOUT, FOE = 0, 4
ATTEMPT_BEGUN = 2


class ScoutOdds(NamedTuple):
    damage: int
    rate: int
    owned: int
    initial_hp: int
    hp: int
    max_hp: int
    foe_attack: int
    attack: int


def _combatant(slot: int, name: int) -> int:
    return Data.COMBATANTS + slot * COMBATANT_SIZE + name


def share(machine: Machine, odds: ScoutOdds) -> int:
    machine.w8(Data.BATTLE + Battle.ACTOR, SCOUT)
    machine.w8(Data.BATTLE + Battle.SCOUT_TARGET, FOE)
    machine.w32(Data.BATTLE + Battle.SCOUT_MOOD, 0)
    machine.w8(Data.PLAYER + Player.MONSTER_COUNT, odds.owned)
    machine.w8(_combatant(FOE, Combatant.SCOUT_RATE), odds.rate)
    for slot, name, value in (
        (FOE, Combatant.INITIAL_HP, odds.initial_hp), (FOE, Combatant.HP, odds.hp),
        (FOE, Combatant.MAX_HP, odds.max_hp), (FOE, Combatant.ATTACK, odds.foe_attack),
        (SCOUT, Combatant.ATTACK, odds.attack),
    ):
        machine.w16(_combatant(slot, name), value)
    return machine.call(Routine.SCOUT_SHARE, odds.damage)


def roll(machine: Machine, chance: int) -> dict[str, str]:
    machine.w8(Data.BATTLE + Battle.SCOUT_STATE, ATTEMPT_BEGUN)
    machine.w16(Data.BATTLE + Battle.SCOUT_CHANCE, chance)
    succeeded = machine.call(Routine.SCOUT_ROLL, 0)
    return {"succeeded": str(succeeded), **snapshot.generators(machine)}
