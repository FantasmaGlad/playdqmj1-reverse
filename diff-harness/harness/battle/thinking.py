from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from harness.arm.addresses import (
    COMBATANT_SIZE,
    EFFECTS,
    Battle,
    Combatant,
    Data,
    Pointer,
    Routine,
)
from harness.arm.machine import Machine, field
from harness.battle import snapshot
from harness.battle.model import INSTINCTS, MEMBER_SLOTS, WITS, Mode

CHOOSING = 3
MANUAL_TACTIC = 4
PLAIN_TACTIC = 3
UNDECIDED = 0xFF
INSTINCT_MASK = 7
UNCHOSEN, ABSENT = 0, 0xFF


@dataclass(frozen=True)
class Verdict:
    skill: int
    target: int | None
    score: int
    generators: Mapping[str, str]


class _Mind:
    def __init__(self, machine: Machine, slot: int, tactic: int):
        self._machine = machine
        self._record = Data.COMBATANTS + slot * COMBATANT_SIZE
        self._tactic = tactic

    def _apply(self, tactic: int, activity: int) -> None:
        self._machine.w32(self._record + Combatant.TACTIC, tactic)
        self._machine.w8(self._record + Combatant.SECOND_ACTION, 0)
        self._machine.w16(Data.BATTLE + Battle.ACTIVITY, activity)

    def __enter__(self) -> None:
        self._apply(self._tactic, CHOOSING)

    def __exit__(self, *_exception) -> None:
        self._apply(MANUAL_TACTIC, 0)


class Thinker:
    def __init__(self, machine: Machine):
        self.machine = machine
        self._mode = Mode.ARENA
        self.strays = self.aimed_by = 0

    def _battle(self, name: int) -> int:
        return self.machine.r8(Data.BATTLE + name)

    def _set_battle(self, name: int, value: int) -> None:
        self.machine.w8(Data.BATTLE + name, value)

    @staticmethod
    def _combatant(slot: int, name: int = 0) -> int:
        return Data.COMBATANTS + slot * COMBATANT_SIZE + name

    def standing(self, slot: int) -> int:
        return self.machine.r8(self._combatant(slot, Combatant.STANDING))

    def is_up(self, slot: int) -> bool:
        return self.standing(slot) == snapshot.UP

    def is_targetable(self, slot: int) -> bool:
        return self.standing(slot) in (0, 1)

    def standing_members(self, side: int) -> list[int]:
        return [slot for slot in MEMBER_SLOTS if slot >> 2 == side and self.is_up(slot)]

    def mp(self, slot: int) -> int:
        return self.machine.r16(self._combatant(slot, Combatant.MP))

    def wit_of(self, wisdom: int) -> int:
        return self.machine.call(Routine.WIT_OF_WISDOM, wisdom)

    def learned_skill(self, slot: int) -> int:
        return self.machine.r8(self._combatant(slot, Combatant.LEARNED_SKILL))

    def is_prepared(self, slot: int) -> bool:
        record = self.machine.read(self._combatant(slot), COMBATANT_SIZE)
        return any(field(record, EFFECTS[name]) for name in ("PreparedRevival", "PreparedHealing"))

    def _choose(self, slot: int, skill: int, target: int) -> None:
        record = self._combatant(slot)
        self.machine.w8(record + Combatant.CHOSEN_SKILL, skill)
        self.machine.w8(record + Combatant.CHOSEN_TARGET, target)

    def await_choices(self) -> None:
        for slot in MEMBER_SLOTS:
            readiness = UNCHOSEN if self.is_up(slot) else ABSENT
            self.machine.w8(self._combatant(slot, Combatant.READINESS), readiness)

    def choose(self, slot: int, tactic: int) -> Verdict:
        self.strays = 0
        self.await_choices()
        with _Mind(self.machine, slot, tactic):
            self.machine.call(Routine.CHOOSE_SKILL, slot)
            score = -1 if tactic == PLAIN_TACTIC else self.latest_score()
            self.machine.w8(self._combatant(slot, Combatant.CHOSEN_TARGET), UNDECIDED)
            self.machine.call(Routine.PICK_TARGET, slot)
        skill, target = self.machine.read(self._combatant(slot, Combatant.CHOSEN_SKILL), 2)
        return self._verdict(skill, target, score)

    def aim(self, slot: int, skill: int) -> int:
        self.strays = 0
        self._choose(slot, skill, UNDECIDED)
        self.machine.call(Routine.PICK_TARGET, slot)
        self.aimed_by = self._routine_of(slot, skill)
        return self.machine.r8(self._combatant(slot, Combatant.CHOSEN_TARGET))

    def _routine_of(self, slot: int, skill: int) -> int:
        wild = self._mode == Mode.SOLO and slot >> 2 == 1
        name, columns, column = (
            (Pointer.AI_TARGET_ENEMY, INSTINCTS, Combatant.INSTINCT) if wild
            else (Pointer.AI_TARGET_ALLY, WITS, Combatant.WIT)
        )
        row = self.machine.r32(name) + skill * columns
        return self.machine.r8(
            row + (self.machine.r8(self._combatant(slot, column)) & INSTINCT_MASK)
        )

    def score(self, slot: int, tactic: int, skill: int) -> Verdict:
        self.await_choices()
        with _Mind(self.machine, slot, tactic):
            self._set_battle(Battle.CANDIDATES, slot)
            self._set_battle(Battle.CANDIDATES + 1, skill)
            self.machine.call(Routine.SCORE_SKILL, 0)
        return self._verdict(skill, None, self.latest_score())

    def holds(self, slot: int, tactic: int, skill: int, condition: int) -> bool:
        self.await_choices()
        with _Mind(self.machine, slot, tactic):
            self._set_battle(Battle.CANDIDATES, slot)
            self._set_battle(Battle.CANDIDATES + 1, skill)
            routine = self.machine.r32(Data.AI_CONDITIONS + 4 * condition)
            return self.machine.call(routine, condition) != 0

    def latest_score(self) -> int:
        return self.machine.s16(Data.BATTLE + Battle.CANDIDATE_SCORE)

    def _verdict(self, skill: int, target: int | None, score: int) -> Verdict:
        return Verdict(skill, target, score, snapshot.generators(self.machine))
