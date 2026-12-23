from __future__ import annotations

import struct
from collections.abc import Mapping
from typing import NamedTuple

from harness.arm import programs, silence
from harness.arm.addresses import (
    BASE_STATS_SIZE,
    COMBATANT_SIZE,
    Battle,
    Combatant,
    Data,
    Memory,
    Player,
    Routine,
)
from harness.arm.machine import ArmFault, Machine
from harness.battle import settlement, snapshot
from harness.battle.bag import Bag, Stock, listed
from harness.battle.deeds import SLOTS, Deeds
from harness.battle.image import TABLE_POINTERS, BattleImage
from harness.battle.model import (
    ATTACK,
    ITEM_SLOTS,
    PSYCHE_UP,
    Mode,
    Order,
    seeds,
)
from harness.battle.model import Battle as BattleSetup
from harness.battle.model import Fighter
from harness.battle.skills import Catalog
from harness.battle.thinking import CHOOSING, MANUAL_TACTIC, UNDECIDED, Thinker

OVERLAY_WORK_AREA = 0x53E0
TURN_STEPS = 4_000
TURN_LIMIT = 60_000_000
ACTING = 4
ALLY_SIDE = 1
ENVENOM_FOE, ENVENOM_TIER = 0x14, 0x1C
WHOLE_SPEED = 10_000
EMPTY_SLOT = 0xFF
READY = 2
PLAN_ORDERS, PLAN_SORT, PLAN_END = 4, 8, 9
FOE_ITEM_MODE = 0x01
OWN_ITEM_SLOT, FOE_ITEM_SLOT = ITEM_SLOTS
DEFEND, TENSES_ALONE = 218, 1 << 2
CANDIDATES = 33
PATTERN_SHIFT = 3
SCOUTING_ASKED, SCOUTING_BEGUN = 1, 2
FULL_GAUGE = 10_000
END_OF_NAME = 0xFF


class Moment(NamedTuple):
    work_area: bytes
    solo: bytes
    synced: bytes
    bag: bytes


class EndlessTurn(ArmFault):
    pass


class Stage(Thinker):
    def __init__(self, image: BattleImage, catalog: Catalog):
        super().__init__(Machine())
        self.machine.write(Memory.MAIN, image.arm9)
        self.machine.write(Memory.OVERLAY, image.overlay)
        self._work_area = Memory.OVERLAY + len(image.overlay)
        self._tables: dict[str, int] = {}
        self._load_tables(image.tables)
        silence.silence(self.machine, silence.BATTLE)
        self.machine.write_words(
            programs.REPEAT_ADDRESS,
            programs.repeat_while(Routine.TURN_STEP, Data.BATTLE + Battle.ACTIVITY, ACTING),
        )
        self.deeds = Deeds(self.machine, catalog)
        self._picker = 0
        self.machine.on_execute(Routine.PICK_TARGET, self._on_pick)
        self.machine.on_execute(Routine.PICK_TARGET_END, self._on_picked)
        self.machine.on_execute(Routine.ENVENOM_TIER_READ, self._on_unset_tier)
        self.lineup: list[tuple[int, int, int]] = []
        self._bag = Bag(self.machine)
        self._foe_stock: Stock = {}

    def _on_pick(self) -> None:
        self._picker = self.machine.argument(0)

    def _on_unset_tier(self) -> None:
        resistances = self.machine.r32(self.machine.stack(ENVENOM_FOE))
        tier = self.machine.r8(resistances + Combatant.RESISTANCES)
        self.machine.w32(self.machine.stack(ENVENOM_TIER), tier)

    def _on_picked(self) -> None:
        record = self._combatant(self._picker)
        if self.machine.r8(record + Combatant.CHOSEN_TARGET) < SLOTS:
            return
        skill = self.deeds.catalog.skill(self.machine.r8(record + Combatant.CHOSEN_SKILL))
        own = self._picker >> 2
        side = own if skill.side == ALLY_SIDE else 1 - own
        self.machine.w8(record + Combatant.CHOSEN_TARGET, self.standing_members(side)[0])
        self.strays += 1

    def _load_tables(self, tables: Mapping[str, bytes]) -> None:
        address = int(Memory.TABLES)
        for name in TABLE_POINTERS:
            self._tables[name] = address
            self.machine.write(address, tables[name])
            address += (len(tables[name]) + 0xFFF) & ~0xFFF

    def use(self, tables: Mapping[str, bytes], catalog: Catalog) -> None:
        for name, table in tables.items():
            self.machine.write(self._tables[name], table)
        self.deeds.catalog = catalog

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
            machine.w8(self._combatant(slot, Combatant.NAME), END_OF_NAME)
        own_stock, self._foe_stock = battle.items
        self._bag.fill(own_stock)
        for slot, fighter in battle.fighters().items():
            self._place(slot, fighter)
        machine.run_span(Routine.OPEN_BATTLE, Routine.OPEN_BATTLE_END, Data.BATTLE)
        for slot, fighter in battle.fighters().items():
            machine.w8(self._combatant(slot, Combatant.WIT), self.wit_of(fighter.wisdom))
            scripted = fighter.pattern << PATTERN_SHIFT | fighter.instinct
            machine.w8(
                self._combatant(slot, Combatant.INSTINCT),
                scripted if battle.mode == Mode.SOLO and slot >> 2 == 1
                else machine.call(Routine.INSTINCT_OF_WISDOM, fighter.wisdom),
            )
        self.seed(battle.seed)
        machine.call(Routine.OPEN_SCRIPTS)

    def _stock(self) -> snapshot.Snapshot:
        foes = {"stock1": listed(self._foe_stock)} if self._mode == Mode.SOLO else {}
        return {"stock0": self._bag.shown(), **foes}

    def _winner(self) -> snapshot.Snapshot:
        if not settlement.is_over(self.machine):
            return {"winner": "none"}
        both_fell = not (self.standing_members(0) or self.standing_members(1))
        if both_fell and self._mode in settlement.EACH_FOR_ITSELF:
            return {}
        before = self.save()
        winner = settlement.winner(self.machine)
        self.restore(before)
        return {"winner": winner}

    def _candidates(self, slot: int, fighter: Fighter) -> bytes:
        if self._mode == Mode.SOLO and slot >> 2 == 1:
            return bytes((*fighter.actions, *fighter.skills))[:CANDIDATES]
        tenses = (PSYCHE_UP,) if fighter.traits & TENSES_ALONE else ()
        return bytes((ATTACK, DEFEND, *tenses, *fighter.skills))

    def _place(self, slot: int, fighter: Fighter) -> None:
        record = bytearray(COMBATANT_SIZE)
        record[Combatant.NAME] = END_OF_NAME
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
            (Combatant.UNSCATHED, 1),
        ):
            record[name] = value
        for name, values in (
            (Combatant.RESISTANCES, bytes(fighter.resistances)), (Combatant.SKILLS, skills),
            (Combatant.CANDIDATES, self._candidates(slot, fighter)),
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

    def draws(self) -> int:
        address = Data.SYNCED_GENERATOR if self._mode.synced else Data.SOLO_GENERATOR
        return self.machine.r32(address)

    def save(self) -> Moment:
        read = self.machine.read
        return Moment(
            read(self._work_area, OVERLAY_WORK_AREA), read(Data.SOLO_GENERATOR, 8),
            read(Data.SYNCED_GENERATOR, 8), self._bag.read(),
        )

    def restore(self, moment: Moment) -> None:
        self.machine.write(self._work_area, moment.work_area)
        self.machine.write(Data.SOLO_GENERATOR, moment.solo)
        self.machine.write(Data.SYNCED_GENERATOR, moment.synced)
        self._bag.write(moment.bag)

    def play(self, orders: tuple[Order, ...]) -> None:
        self._plan_turn(orders)
        self._open_turn()
        if self.machine.call(programs.REPEAT_ADDRESS, TURN_STEPS, limit=TURN_LIMIT) == 0:
            state = self.machine.r16(Data.BATTLE + Battle.MACHINE_STATE)
            raise EndlessTurn(f"the turn never ends: machine state {state}, lineup {self.lineup}")
        for order in orders:
            if order.kind != "item":
                record = self._combatant(order.actor)
                chosen = self.machine.r8(record + Combatant.CHOSEN_SKILL)
                self.machine.w8(record + Combatant.LAST_SKILL, chosen)

    def plan_scouting(self, orders: tuple[Order, ...], target: int, rate: int, owned: int) -> None:
        self.machine.w8(self._combatant(target, Combatant.SCOUT_RATE), rate)
        self.machine.w8(Data.PLAYER + Player.MONSTER_COUNT, owned)
        self._set_battle(Battle.SCOUT_STATE, SCOUTING_ASKED)
        self._set_battle(Battle.SCOUT_TARGET, target)
        self.machine.w16(Data.BATTLE + Battle.SCOUT_GAUGE, FULL_GAUGE)
        self._plan_turn(orders)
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

    def _plan_turn(self, orders: tuple[Order, ...]) -> None:
        self._check_complete(orders)
        self.deeds.clear()
        self.strays = 0
        self.await_choices()
        self._give(orders)
        self.machine.w16(Data.BATTLE + Battle.ACTIVITY, CHOOSING)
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
            slot = order.actor
            if order.kind == "item":
                continue
            minded = order.kind == "mind"
            self.machine.w32(
                self._combatant(slot, Combatant.TACTIC), order.id if minded else MANUAL_TACTIC
            )
            if minded or self.is_prepared(slot):
                self._choose(slot, UNDECIDED, UNDECIDED)
            elif self.deeds.swings_group_weapon(slot, order.id):
                self._choose(slot, order.id, self.standing_members(1 - (slot >> 2))[0])
            elif self.deeds.catalog.skill(order.id).spread:
                self._choose(slot, order.id, UNDECIDED)
            else:
                self._choose(slot, order.id, order.target)

    def _plan(self, state: int) -> None:
        self.machine.w16(Data.BATTLE + Battle.PLAN_STATE, state)
        self.machine.call(Routine.PLAN_STEP)

    def _give_items(self, orders: tuple[Order, ...]) -> None:
        self._set_battle(Battle.ITEM, UNDECIDED)
        for order in orders:
            if order.kind != "item":
                continue
            standing = self.standing_members(order.actor >> 2)
            reaches_many = self.deeds.catalog.item(order.id).reaches_many
            target = standing[0] if reaches_many and standing else order.target
            self._choose(order.actor, order.id, target)
            if order.actor == OWN_ITEM_SLOT:
                self._set_battle(Battle.ITEM, order.id)
                self._set_battle(Battle.ITEM_PLACE, self._bag.read().find(order.id))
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
        return {
            **snapshot.observe(self.machine), **self.deeds.shown(), **self._stock(),
            **self._winner(),
        }
