from __future__ import annotations

import struct

from harness.arm.addresses import COMBATANT_SIZE, RESULT_SIZE, Battle, Combatant, Data, Routine
from harness.arm.machine import ArmFault, Machine
from harness.battle import snapshot
from harness.battle.skills import Catalog

SLOTS = 8
MANA_SKILLS = frozenset((37, 38, 63, 158, 159))
MANA_ITEMS = frozenset((6, 7, 8))
DAMAGE_KIND, REVIVAL_KIND, HEALING_KINDS = 1, 4, frozenset((2, 4, 5))
TURNED_FLAG = 2


class Deeds:
    def __init__(self, machine: Machine, catalog: Catalog):
        self._machine = machine
        self.catalog = catalog
        self.amounts: list[str] = []
        self.performed: list[int] = []
        self._machine.on_execute(Routine.ACTION_FORMULA, self._on_formula)
        self._machine.on_execute(Routine.APPLY_SKILL, lambda: self._on_apply(False, False))
        self._machine.on_execute(Routine.APPLY_ITEM, lambda: self._on_apply(True, False))
        self._machine.on_execute(Routine.APPLY_REFLECTION, lambda: self._on_apply(False, True))

    def clear(self) -> None:
        self.amounts.clear()
        self.performed.clear()

    def _on_formula(self) -> None:
        self.performed.append(self._machine.r8(Data.BATTLE + Battle.SKILL))

    def _on_apply(self, is_item: bool, reflected: bool) -> None:
        actor, target, action = self._machine.read(Data.BATTLE + Battle.ACTOR, 3)
        if action in (MANA_ITEMS if is_item else MANA_SKILLS):
            return
        focus = actor if reflected else target
        if focus >= SLOTS:
            raise ArmFault(f"skill {action} of slot {actor} is applied to slot {focus}")
        results = self._machine.read(Data.RESULTS, RESULT_SIZE * SLOTS)
        for slot in self._reached(actor, focus, action, is_item):
            flags, kind, amount = struct.unpack_from("<IBxh", results, slot * RESULT_SIZE)
            kind &= 0x3F
            if amount == 0 or bool(flags & TURNED_FLAG) != reflected:
                continue
            if kind == REVIVAL_KIND and reflected and self._is_up(target):
                continue
            if kind == DAMAGE_KIND:
                self.amounts.append(f"-{amount}")
            elif kind in HEALING_KINDS:
                self.amounts.append(f"+{amount}")

    def _reached(self, actor: int, focus: int, action: int, is_item: bool) -> tuple[int, ...]:
        whole_side = self.catalog.item(action).whole_side if is_item else (
            self.catalog.skill(action).whole_side or self.swings_group_weapon(actor, action)
        )
        first = focus & 4
        return tuple(range(first, first + 3)) if whole_side else (focus,)

    def swings_group_weapon(self, slot: int, skill: int) -> bool:
        weapon = self._machine.r16(Data.COMBATANTS + slot * COMBATANT_SIZE + Combatant.WEAPON)
        return skill == 0 and self.catalog.is_group_weapon(weapon)

    def _is_up(self, slot: int) -> bool:
        standing = Data.COMBATANTS + slot * COMBATANT_SIZE + Combatant.STANDING
        return self._machine.r8(standing) == snapshot.UP
