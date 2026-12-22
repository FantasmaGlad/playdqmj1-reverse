from __future__ import annotations

import struct
from collections.abc import Mapping
from dataclasses import dataclass
from typing import NamedTuple

from harness.arm import programs, silence
from harness.arm.addresses import (
    BASE_STATS_SIZE,
    COMBATANT_SIZE,
    EFFECTS,
    RESULT_SIZE,
    Battle,
    Combatant,
    Data,
    Memory,
    Player,
    Pointer,
    Routine,
)
from harness.arm.machine import ArmFault, Machine, field
from harness.battle import snapshot
from harness.battle.model import ITEM_SLOTS, MEMBER_SLOTS, Mode, Order, seeds
from harness.battle.model import Battle as BattleSetup
from harness.battle.model import Fighter
from harness.battle.skills import Catalog

TABLE_POINTERS = {
    "DamageTbl.bin": (Pointer.DAMAGE, 0),
    "TokugiDataTbl.bin": (Pointer.TOKUGI, 0),
    "DamageItemTbl.bin": (Pointer.DAMAGE_ITEMS, 0),
    "ItemTbl.bin": (Pointer.BATTLE_ITEMS, 8),
    "AI_ActionTBL.bin": (Pointer.AI_ACTION, 0),
    "AI_CorrectTbl.bin": (Pointer.AI_CORRECT, 0),
    "AI_IntelTBL.bin": (Pointer.AI_INTEL, 0),
    "AI_PatternTbl.bin": (Pointer.AI_PATTERN, 0),
    "AI_TargetSelectAllyTbl.bin": (Pointer.AI_TARGET_ALLY, 0),
    "AI_TargetSelectEnemyTbl.bin": (Pointer.AI_TARGET_ENEMY, 0),
    "AI_TargetSelectItemTbl.bin": (Pointer.AI_TARGET_ITEM, 0),
}
OVERLAY_WORK_AREA = 0x53E0
TURN_STEPS = 4_000
TURN_LIMIT = 60_000_000
SLOTS = 8
ACTING = 4
CHOOSING = 3
MANUAL_TACTIC = 4
WHOLE_SPEED = 10_000
EMPTY_SLOT = 0xFF
UNDECIDED = 0xFF
READY = 2
PLAN_ORDERS, PLAN_SORT, PLAN_END = 4, 8, 9
FOE_ITEM_MODE = 0x01
OWN_ITEM_SLOT, FOE_ITEM_SLOT = ITEM_SLOTS
PLAIN_TACTIC = 3
DULL = 0
MANA_SKILLS = frozenset((37, 38, 63, 158, 159))
MANA_ITEMS = frozenset((6, 7, 8))
DAMAGE_KIND, REVIVAL_KIND, HEALING_KINDS = 1, 4, frozenset((2, 4, 5))
TURNED_FLAG = 2
SCOUTING_ASKED, SCOUTING_BEGUN = 1, 2
FULL_GAUGE = 10_000


@dataclass(frozen=True)
class BattleImage:
    arm9: bytes
    overlay: bytes
    tables: Mapping[str, bytes]


@dataclass(frozen=True)
class Verdict:
    skill: int
    target: int | None
    score: int
    generators: Mapping[str, str]


class Moment(NamedTuple):
    work_area: bytes
    solo: bytes
    synced: bytes


class EndlessTurn(ArmFault):
    pass


class Stage:
    def __init__(self, image: BattleImage, catalog: Catalog):
        self.machine = Machine()
        self.machine.write(Memory.MAIN, image.arm9)
        self.machine.write(Memory.OVERLAY, image.overlay)
        self._work_area = Memory.OVERLAY + len(image.overlay)
        self._tables: dict[str, int] = {}
        self._load_tables(image.tables)
        self._catalog = catalog
        silence.silence(self.machine, silence.BATTLE)
        self.machine.write_words(
            programs.REPEAT_ADDRESS,
            programs.repeat_while(Routine.TURN_STEP, Data.BATTLE + Battle.ACTIVITY, ACTING),
        )
        self.amounts: list[str] = []
        self.performed: list[int] = []
        self.lineup: list[tuple[int, int, int]] = []
        self._mode = Mode.ARENA
        self._wits = [DULL] * SLOTS
        self._watch_actions()

    def _load_tables(self, tables: Mapping[str, bytes]) -> None:
        address = int(Memory.TABLES)
        for name in TABLE_POINTERS:
            self._tables[name] = address
            self.machine.write(address, tables[name])
            address += (len(tables[name]) + 0xFFF) & ~0xFFF

    def use(self, tables: Mapping[str, bytes], catalog: Catalog) -> None:
        for name, table in tables.items():
            self.machine.write(self._tables[name], table)
        self._catalog = catalog

    def _watch_actions(self) -> None:
        self.machine.on_execute(Routine.ACTION_FORMULA, self._on_formula)
        self.machine.on_execute(Routine.APPLY_SKILL, lambda: self._on_apply(False, False))
        self.machine.on_execute(Routine.APPLY_ITEM, lambda: self._on_apply(True, False))
        self.machine.on_execute(Routine.APPLY_REFLECTION, lambda: self._on_apply(False, True))

    def _on_formula(self) -> None:
        self.performed.append(self._battle(Battle.SKILL))

    def _on_apply(self, is_item: bool, reflected: bool) -> None:
        actor, target, action = self.machine.read(Data.BATTLE + Battle.ACTOR, 3)
        if action in (MANA_ITEMS if is_item else MANA_SKILLS):
            return
        focus = actor if reflected else target
        if focus >= SLOTS:
            raise ArmFault(f"skill {action} of slot {actor} is applied to slot {focus}")
        results = self.machine.read(Data.RESULTS, RESULT_SIZE * SLOTS)
        for slot in self._reached(actor, focus, action, is_item):
            flags, kind, amount = struct.unpack_from("<IBxh", results, slot * RESULT_SIZE)
            kind &= 0x3F
            if amount == 0 or bool(flags & TURNED_FLAG) != reflected:
                continue
            if kind == REVIVAL_KIND and reflected and self.is_up(target):
                continue
            if kind == DAMAGE_KIND:
                self.amounts.append(f"-{amount}")
            elif kind in HEALING_KINDS:
                self.amounts.append(f"+{amount}")

    def _reached(self, actor: int, focus: int, action: int, is_item: bool) -> tuple[int, ...]:
        whole_side = self._catalog.item(action).whole_side if is_item else (
            self._catalog.skill(action).whole_side or self._swings_group_weapon(actor, action)
        )
        first = focus & 4
        return tuple(range(first, first + 3)) if whole_side else (focus,)

    def _swings_group_weapon(self, slot: int, skill: int) -> bool:
        weapon = self.machine.r16(self._combatant(slot, Combatant.WEAPON))
        return skill == 0 and self._catalog.is_group_weapon(weapon)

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

    def hp(self, slot: int) -> int:
        return self.machine.r16(self._combatant(slot, Combatant.HP))

    def wit(self, slot: int) -> int:
        return self._wits[slot]

    def learned_skill(self, slot: int) -> int:
        return self.machine.r8(self._combatant(slot, Combatant.LEARNED_SKILL))

    def is_prepared(self, slot: int) -> bool:
        record = self.machine.read(self._combatant(slot), COMBATANT_SIZE)
        return any(field(record, EFFECTS[name]) for name in ("PreparedRevival", "PreparedHealing"))

    def start(self, battle: BattleSetup) -> None:
        machine = self.machine
        machine.write(self._work_area, bytes(OVERLAY_WORK_AREA))
        for name, (pointer, skipped) in TABLE_POINTERS.items():
            machine.w32(pointer, self._tables[name] + skipped)
        counts = [len(team) for team in battle.teams]
        self._mode = battle.mode
        for name, value in (
            (Battle.MODE, battle.mode), (Battle.SECOND_SIDE, 4),
            (Battle.FIRST_COUNT, counts[0]), (Battle.SECOND_COUNT, counts[1]),
        ):
            self._set_battle(name, value)
        machine.w16(Data.BATTLE + Battle.SPEED, WHOLE_SPEED)
        machine.write(Data.BATTLE + Battle.INTERCEPTORS - 1, bytes((EMPTY_SLOT,) * 4))
        for slot in range(SLOTS):
            machine.w8(self._combatant(slot, Combatant.STANDING), EMPTY_SLOT)
        self._wits = [DULL] * SLOTS
        for slot, fighter in battle.fighters().items():
            self._place(slot, fighter)
            self._wits[slot] = machine.call(Routine.WIT_OF_WISDOM, fighter.wisdom)
        machine.run_span(Routine.OPEN_BATTLE, Routine.OPEN_BATTLE_END, Data.BATTLE)
        self.seed(battle.seed)

    def _place(self, slot: int, fighter: Fighter) -> None:
        record = bytearray(COMBATANT_SIZE)
        attributes = (fighter.attack, fighter.defense, fighter.agility, fighter.wisdom)
        vitals = (fighter.hp, fighter.hp, fighter.mp, fighter.mp)
        skills = bytes(fighter.skills)
        struct.pack_into("<8H", record, Combatant.HP, *vitals, *attributes)
        struct.pack_into("<II", record, Combatant.TACTIC, MANUAL_TACTIC, MANUAL_TACTIC)
        struct.pack_into("<I", record, Combatant.TRAITS, fighter.traits)
        struct.pack_into("<H", record, Combatant.INITIAL_HP, fighter.hp)
        for name, value in (
            (Combatant.FAMILY, fighter.family), (Combatant.LEVEL, fighter.level),
            (Combatant.WEAPON, fighter.weapon), (Combatant.READINESS, READY),
        ):
            record[name] = value
        for name, values in (
            (Combatant.RESISTANCES, bytes(fighter.resistances)), (Combatant.SKILLS, skills),
            (Combatant.CANDIDATES + 1, skills),
        ):
            record[name : name + len(values)] = values
        self.machine.write(self._combatant(slot), bytes(record))
        self.machine.write(
            Data.BASE_STATS + slot * BASE_STATS_SIZE, struct.pack("<4H", *attributes)
        )

    def seed(self, seed: tuple[int, int]) -> None:
        solo, synced = seeds(self._mode, seed)
        self.machine.write_words(Data.SOLO_GENERATOR, solo)
        self.machine.write_words(Data.SYNCED_GENERATOR, synced)

    def save(self) -> Moment:
        read = self.machine.read
        return Moment(
            read(self._work_area, OVERLAY_WORK_AREA), read(Data.SOLO_GENERATOR, 8),
            read(Data.SYNCED_GENERATOR, 8),
        )

    def restore(self, moment: Moment) -> None:
        self.machine.write(self._work_area, moment.work_area)
        self.machine.write(Data.SOLO_GENERATOR, moment.solo)
        self.machine.write(Data.SYNCED_GENERATOR, moment.synced)

    def play(self, orders: tuple[Order, ...], dull: bool = False) -> None:
        self._plan_turn(orders, dull)
        self._open_turn()
        if self.machine.call(programs.REPEAT_ADDRESS, TURN_STEPS, limit=TURN_LIMIT) == 0:
            state = self.machine.r16(Data.BATTLE + Battle.MACHINE_STATE)
            raise EndlessTurn(f"the turn never ends: machine state {state}, lineup {self.lineup}")
        for order in orders:
            if order.kind == "skill":
                record = self._combatant(order.actor)
                chosen = self.machine.r8(record + Combatant.CHOSEN_SKILL)
                self.machine.w8(record + Combatant.LAST_SKILL, chosen)

    def plan_scouting(self, orders: tuple[Order, ...], target: int, rate: int, owned: int) -> None:
        self.machine.w8(self._combatant(target, Combatant.SCOUT_RATE), rate)
        self.machine.w8(Data.PLAYER + Player.MONSTER_COUNT, owned)
        self._set_battle(Battle.SCOUT_STATE, SCOUTING_ASKED)
        self._set_battle(Battle.SCOUT_TARGET, target)
        self.machine.w16(Data.BATTLE + Battle.SCOUT_GAUGE, FULL_GAUGE)
        self._plan_turn(orders, False)
        self._set_battle(Battle.SCOUT_STATE, SCOUTING_BEGUN)

    def scout(self) -> dict[str, str]:
        self._open_turn()
        self.machine.call(
            programs.REPEAT_ADDRESS, TURN_STEPS, limit=TURN_LIMIT, stop=Routine.SCOUT_SETTLED
        )
        return {
            "chance": str(self.machine.r16(Data.BATTLE + Battle.SCOUT_CHANCE)),
            "succeeded": str(self.machine.r32(Data.BATTLE + Battle.SCOUT_SUCCESS)),
            **snapshot.generators(self.machine),
        }

    def _plan_turn(self, orders: tuple[Order, ...], dull: bool) -> None:
        self._check_complete(orders)
        self.amounts.clear()
        self.performed.clear()
        for slot, wit in enumerate(self._wits):
            self.machine.w8(self._combatant(slot, Combatant.WIT), DULL if dull else wit)
        self._give(orders)
        self._plan(PLAN_ORDERS)
        self._give_items(orders)
        self._build_lineup(orders)
        self._plan(PLAN_SORT)
        self._plan(PLAN_END)
        self.lineup = self._lineup()

    def _check_complete(self, orders: tuple[Order, ...]) -> None:
        given = {order.actor for order in orders}
        standing = self.standing_members(0) + self.standing_members(1)
        if idle := [slot for slot in standing if slot not in given]:
            raise ArmFault(f"slots {idle} stand without an order, which the game never allows")

    def _give(self, orders: tuple[Order, ...]) -> None:
        for order in orders:
            if order.kind == "item":
                continue
            slot = order.actor
            if self.is_prepared(slot):
                self._choose(slot, UNDECIDED, UNDECIDED)
            elif self._swings_group_weapon(slot, order.id):
                self._choose(slot, order.id, self.standing_members(1 - (slot >> 2))[0])
            elif self._catalog.skill(order.id).spread:
                self._choose(slot, order.id, UNDECIDED)
            else:
                self._choose(slot, order.id, order.target)

    def _choose(self, slot: int, skill: int, target: int) -> None:
        record = self._combatant(slot)
        self.machine.w8(record + Combatant.CHOSEN_SKILL, skill)
        self.machine.w8(record + Combatant.CHOSEN_TARGET, target)

    def _plan(self, state: int) -> None:
        self.machine.w16(Data.BATTLE + Battle.PLAN_STATE, state)
        self.machine.call(Routine.PLAN_STEP)

    def _give_items(self, orders: tuple[Order, ...]) -> None:
        self._set_battle(Battle.ITEM, UNDECIDED)
        for order in orders:
            if order.kind != "item":
                continue
            standing = self.standing_members(order.actor >> 2)
            reaches_many = self._catalog.item(order.id).reaches_many
            target = standing[0] if reaches_many and standing else order.target
            self._choose(order.actor, order.id, target)
            if order.actor == OWN_ITEM_SLOT:
                self._set_battle(Battle.ITEM, order.id)
                self._set_battle(Battle.ITEM_TARGET, target)

    def _build_lineup(self, orders: tuple[Order, ...]) -> None:
        self.machine.run_span(Routine.LINEUP_BUILD, Routine.LINEUP_BUILD_FOE_ITEM, Data.BATTLE)
        if any(order.actor == FOE_ITEM_SLOT for order in orders):
            self._set_battle(Battle.MODE, FOE_ITEM_MODE)
            self.machine.run_span(
                Routine.LINEUP_BUILD_FOE_ITEM, Routine.LINEUP_BUILD_END, Data.BATTLE
            )
            self._set_battle(Battle.MODE, self._mode)

    def _lineup(self) -> list[tuple[int, int, int]]:
        order = self.machine.read(
            Data.BATTLE + Battle.LINEUP, self._battle(Battle.LINEUP_COUNT)
        )
        records = ((slot, self._combatant(slot, Combatant.CHOSEN_SKILL)) for slot in order)
        return [(slot, *self.machine.read(record, 2)) for slot, record in records]

    def _open_turn(self) -> None:
        self._set_battle(Battle.LINEUP_CURSOR, 0)
        for slot in ITEM_SLOTS:
            self.machine.w8(self._combatant(slot, Combatant.READINESS), READY)
        states = Battle.PLAN_STATE - Battle.MACHINE_STATES
        self.machine.write(Data.BATTLE + Battle.MACHINE_STATES, bytes(states))
        self._set_battle(Battle.TURN_PHASE, 0)

    def observe(self) -> snapshot.Snapshot:
        return snapshot.observe(self.machine) | {"amounts": ",".join(self.amounts)}

    def choose(self, slot: int, tactic: int) -> Verdict:
        with _Mind(self, slot, tactic, 0):
            self.machine.call(Routine.CHOOSE_SKILL, slot)
        score = -1 if tactic == PLAIN_TACTIC else self._candidate_score()
        self.machine.w8(self._combatant(slot, Combatant.CHOSEN_TARGET), UNDECIDED)
        self.machine.call(Routine.PICK_TARGET, slot)
        skill, target = self.machine.read(self._combatant(slot, Combatant.CHOSEN_SKILL), 2)
        return self._verdict(skill, target, score)

    def score(self, slot: int, tactic: int, instinct: int, skill: int) -> Verdict:
        with _Mind(self, slot, tactic, instinct):
            self._set_battle(Battle.CANDIDATES, slot)
            self._set_battle(Battle.CANDIDATES + 1, skill)
            self.machine.call(Routine.SCORE_SKILL, 0)
        return self._verdict(skill, None, self._candidate_score())

    def _candidate_score(self) -> int:
        return self.machine.s16(Data.BATTLE + Battle.CANDIDATE_SCORE)

    def _verdict(self, skill: int, target: int | None, score: int) -> Verdict:
        return Verdict(skill, target, score, snapshot.generators(self.machine))


class _Mind:
    def __init__(self, stage: Stage, slot: int, tactic: int, instinct: int):
        self._machine = stage.machine
        self._record = Data.COMBATANTS + slot * COMBATANT_SIZE
        self._values = tactic, stage.wit(slot), instinct, CHOOSING

    def _apply(self, tactic: int, wit: int, instinct: int, activity: int) -> None:
        self._machine.w32(self._record + Combatant.TACTIC, tactic)
        self._machine.w8(self._record + Combatant.WIT, wit)
        self._machine.w8(self._record + Combatant.INSTINCT, instinct)
        self._machine.w16(Data.BATTLE + Battle.ACTIVITY, activity)

    def __enter__(self) -> None:
        self._apply(*self._values)

    def __exit__(self, *_exception) -> None:
        self._apply(MANUAL_TACTIC, DULL, 0, 0)
