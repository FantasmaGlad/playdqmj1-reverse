from __future__ import annotations

from harness.arm.addresses import (
    BATTLE_SIZE,
    COMBATANT_SIZE,
    EFFECTS,
    HEADWIND,
    INTERCEPTION,
    PREPARED_HEALING_SHARE,
    SEALED,
    STAGES,
    Battle,
    Bits,
    Combatant,
    Data,
)
from harness.arm.machine import Machine, field, turns
from harness.battle.model import MEMBER_SLOTS

ABSENT = 0xFF
UP = 0
STATS = {
    "hp": Combatant.HP,
    "mp": Combatant.MP,
    "attack": Combatant.ATTACK,
    "defense": Combatant.DEFENSE,
    "agility": Combatant.AGILITY,
    "wisdom": Combatant.WISDOM,
}

Snapshot = dict[str, str]


def _effect(name: str, record: bytes, bits: Bits) -> str:
    level = field(record, bits)
    if name == "Poison" and level & 2:
        level = 2
    if name == "PreparedHealing" and level:
        level = field(record, PREPARED_HEALING_SHARE) + 1
    return f"{level}:{turns(record, bits) if level else 0}"


def _stage(record: bytes, bits: Bits) -> str:
    raw = field(record, bits)
    level = raw - 16 if raw & 8 else raw
    return f"{level}:{turns(record, bits) if level else 0}"


def _combatant(slot: int, record: bytes) -> Snapshot:
    shown = {"alive": str(int(record[Combatant.STANDING] == UP))}
    for name, offset in STATS.items():
        shown[name] = str(int.from_bytes(record[offset : offset + 2], "little"))
    shown["tension"] = str(record[Combatant.TENSION] & 7)
    shown["learned"] = str(record[Combatant.LEARNED_SKILL])
    shown |= {name: _effect(name, record, bits) for name, bits in EFFECTS.items()}
    shown |= {name: _stage(record, bits) for name, bits in STAGES.items()}
    return {f"{slot}.{name}": value for name, value in shown.items()}


def _side(side: int, battle: bytes) -> Snapshot:
    record = battle[side:]
    intercepted = field(record, INTERCEPTION)
    interceptor = battle[Battle.INTERCEPTORS + 2 * side]
    return {
        f"side{side}.headwind": str(field(record, HEADWIND)),
        f"side{side}.sealed": str(field(record, SEALED)),
        f"side{side}.interceptor": str(interceptor) if intercepted else "none",
    }


def generators(machine: Machine) -> Snapshot:
    return {
        name: f"{machine.r32(address)}:{machine.r32(address + 4)}"
        for name, address in (("solo", Data.SOLO_GENERATOR), ("synced", Data.SYNCED_GENERATOR))
    }


def observe(machine: Machine) -> Snapshot:
    shown: Snapshot = {}
    combatants = machine.read(Data.COMBATANTS, COMBATANT_SIZE * 8)
    for slot in MEMBER_SLOTS:
        record = combatants[slot * COMBATANT_SIZE : (slot + 1) * COMBATANT_SIZE]
        if record[Combatant.STANDING] != ABSENT:
            shown |= _combatant(slot, record)
    battle = machine.read(Data.BATTLE, BATTLE_SIZE)
    return shown | _side(0, battle) | _side(1, battle) | generators(machine)
