from __future__ import annotations

from collections import Counter
from dataclasses import replace
from itertools import cycle
from random import Random

from harness.arm.machine import ArmFault
from harness.battle.match import Match
from harness.battle.minds import ConditionMeter
from harness.battle.model import (
    INSTINCTS,
    ITEM_SLOTS,
    MEMBER_SLOTS,
    SCRIPT_ACTIONS,
    SCRIPT_PATTERNS,
    Battle,
    Fighter,
    Mode,
    Order,
)
from harness.battle.skills import ITEMS
from harness.battle.stage import EndlessTurn
from harness.core.driver import DriverFault
from harness.report import Divergence, Outcome, fault

BATTLES = 1_900
KNOWN_LOOPS = 3
ENDLESS = "endless"
CONSTANT_TACTICS = (0, 2, 3)
DUE = {
    "battles": BATTLES, "turns": 13_070, "orders": 59_871, "items": 6_515, "actions": 51_769,
    "choices": 12_373, "scores": 663, "aims": 156_876, "weighed": 13_073, ENDLESS: KNOWN_LOOPS,
}
AIMING_ROUTINES = (1, 3, *range(6, 81), *range(82, 124), *range(127, 130), *range(138, 149))
TURNS = 12
AIMS = 12
MINDED_BATTLES, MINDED_FIGHTERS = 0.4, 0.6
KNOWN_TRAITS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, *range(13, 23), 24, 25)
NOTABLE_WEAPONS = (0, 0, 0, 96, 100, 104, 109, 114, 118, 119, 123, 124, 125, 130, 134)
STEALING_SKILLS = frozenset((110, 111))
REFLECTING_SKILLS = frozenset((66, 69, 147, 178, 179, 180))
SKILL_WEIGHTS = {219: 0.02, 31: 0.3, 41: 0.3, 163: 0.3, 172: 0.3}
COMMON_SKILLS = frozenset((0, 218, 220))
ITEM_STOCK = (1, 2, 3)
RELEASED_REVIVAL = 244
OWN, ALLY, FOE, EITHER = range(4)


def _fighter(match: Match, random: Random, solo: bool, reflecting: bool) -> Fighter:
    catalog = match.catalog
    sturdy = random.random() < 0.7
    offered = [
        id for id in catalog.active_skills if not (solo and id in STEALING_SKILLS)
    ]
    weights = [SKILL_WEIGHTS.get(id, 1.0) for id in offered]
    known = {random.choices(offered, weights)[0] for _ in range(random.randint(8, 29))} - {0}
    if reflecting:
        sturdy, known = True, set(sorted(known)[:23]) | REFLECTING_SKILLS
    trait_chance = random.choice((0.0, 0.05, 0.2))
    usual_tier, level = random.randint(0, 7), random.randint(1, 99)
    return Fighter(
        hp=random.randint(300, 999) if sturdy else random.randint(1, 200),
        mp=999 if reflecting else random.choice(
            (0, random.randint(1, 30), random.randint(100, 999))
        ),
        attack=random.randint(0, 999),
        defense=random.randint(1, 999),
        agility=random.randint(0, 999),
        wisdom=random.randint(0, 999),
        level=level,
        family=random.randint(0, 9),
        weapon=(
            random.choice(NOTABLE_WEAPONS) if random.random() < 0.8 else random.randint(0, 140)
        ),
        resistances=tuple(_tier(random, reflecting, usual_tier) for _ in range(28)),
        traits=sum(1 << bit for bit in KNOWN_TRAITS if random.random() < trait_chance),
        skills=tuple(sorted(known)),
        instinct=level % INSTINCTS, pattern=random.randrange(SCRIPT_PATTERNS),
        actions=tuple(random.choices((0, *sorted(known)), k=SCRIPT_ACTIONS)),
    )


def _tier(random: Random, reflecting: bool, usual: int) -> int:
    if reflecting:
        return random.choice((6, 7, 1, 0))
    return random.choice((0, 1, 1, 1, 2, 3, 4, usual, random.randint(0, 7)))


def _battle(match: Match, number: int, random: Random) -> Battle:
    mode = random.choice(tuple(Mode))
    reflecting = number % 3 == 0
    teams = tuple(
        tuple(
            _fighter(match, random, mode == Mode.SOLO, reflecting)
            for _ in range(random.choice((1, 2, 3, 3, 3)))
        )
        for _ in range(2)
    )
    seed = random.randint(0, 1_000), random.getrandbits(32)
    stocks = tuple(
        dict(zip(sorted(random.sample(ITEMS, 6)), cycle(ITEM_STOCK)))
        for _ in range(2)
    )
    return Battle(teams, mode, seed, stocks)


class Commander:
    def __init__(self, match: Match, battle: Battle, random: Random):
        self._match = match
        self._random = random
        self._stocks = [Counter(stock) for stock in battle.items]
        self._known = {slot: set(own.skills) for slot, own in battle.fighters().items()}
        self._solo = battle.mode == Mode.SOLO
        chosen = random.random() < MINDED_BATTLES
        self._minds = {
            slot: 0 if self._solo and slot >> 2 == 1 else random.randint(0, 3)
            for slot in battle.fighters()
            if chosen and random.random() < MINDED_FIGHTERS
        }

    def orders(self) -> tuple[Order, ...]:
        random, stage = self._random, self._match.stage
        orders = []
        for slot in MEMBER_SLOTS:
            if not stage.is_up(slot):
                continue
            if slot in self._minds:
                orders.append(Order(slot, slot, self._minds[slot], "mind"))
                continue
            skill = self._skill(slot)
            orders.append(Order(slot, self._target(slot, skill), skill))
        for side, stock in enumerate(self._stocks):
            if random.random() < 0.25 and +stock:
                target = random.choice(self._targetable(side))
                item = random.choice(sorted(+stock))
                stock[item] -= 1
                orders.append(Order(ITEM_SLOTS[side], target, item, "item"))
        return tuple(orders)

    def _skill(self, slot: int) -> int:
        random = self._random
        known = self._known[slot] | COMMON_SKILLS
        learned = {self._match.stage.learned_skill(slot)} - {0}
        payable = [id for id in sorted(known | learned) if self._can_pay(slot, id)]
        skill = 0 if random.random() < 0.08 else random.choice(payable)
        if known >= REFLECTING_SKILLS and random.random() < 0.3:
            skill = random.choice(sorted(REFLECTING_SKILLS & set(payable)) or [skill])
        return skill

    def _can_pay(self, slot: int, skill: int) -> bool:
        cost, mp = self._match.catalog.skill(skill).cost, self._match.stage.mp(slot)
        return mp != 0 if cost < 0 else mp >= cost

    def _targetable(self, side: int) -> list[int]:
        stage = self._match.stage
        return [slot for slot in MEMBER_SLOTS if slot >> 2 == side and stage.is_targetable(slot)]

    def _target(self, slot: int, skill: int) -> int:
        own, either = slot >> 2, self._random.choice((0, 1))
        aim = self._match.catalog.skill(skill).side
        if aim == OWN:
            return slot
        side = {ALLY: own, FOE: 1 - own, EITHER: either}[aim]
        return self._random.choice(self._targetable(side))

    def question_a_mind(self, counts) -> tuple:
        random, match = self._random, self._match
        slot = random.choice(match.stage.standing_members(0) + match.stage.standing_members(1))
        tactic = random.randint(0, 3)
        if match.stage.is_prepared(slot):
            return ()
        if self._solo and slot >> 2 == 1 and random.random() < 0.5:
            skill = random.choice(match.catalog.active_skills)
            counts["scores"] += 1
            return match.judge_skill(slot, tactic, skill)
        counts["choices"] += 1
        return match.judge(slot, tactic)

    def question_conditions(self, counts) -> tuple:
        random, match = self._random, self._match
        slot = random.choice(match.stage.standing_members(0) + match.stage.standing_members(1))
        counts["weighed"] += 1
        return match.weigh(slot, random.choice(CONSTANT_TACTICS), self._offered(1)[0])

    def _offered(self, count: int) -> list[int]:
        return self._random.sample([
            id for id in self._match.catalog.active_skills
            if not (self._solo and id in STEALING_SKILLS)
        ], count)

    def question_aims(self, counts) -> tuple:
        random, match = self._random, self._match
        slot = random.choice(match.stage.standing_members(0) + match.stage.standing_members(1))
        counts["aims"] += AIMS
        return match.aim(slot, self._offered(AIMS))


def _is_known_loop(match: Match) -> bool:
    stage = match.stage
    if any(skill == RELEASED_REVIVAL for _, skill, _ in stage.lineup):
        return True
    used_item = any(slot in ITEM_SLOTS for slot, _, _ in stage.lineup)
    return used_item and not (stage.standing_members(0) and stage.standing_members(1))


def play_battle(match: Match, number: int, narrate=lambda _: None) -> Outcome:
    outcome = Outcome()
    random = Random(number)
    battle = _battle(match, number, random)
    match.start(battle)
    commander = Commander(match, battle, random)
    match.counts.clear()
    match.longest_log = 0
    for turn in range(TURNS):
        if not match.stage.standing_members(0) or not match.stage.standing_members(1):
            break
        place = f"turn {turn + 1}"
        try:
            differences = commander.question_a_mind(outcome.counts)
            differences = differences or commander.question_aims(outcome.counts)
            differences = differences or commander.question_conditions(outcome.counts)
            place += " mind" if differences else ""
            orders = () if differences else commander.orders()
            if orders:
                narrate(f"{place}: {'; '.join(order.request() for order in orders)}")
                differences = match.play(*orders)
                narrate(f"  {match.events()}")
        except EndlessTurn as error:
            loop = ENDLESS if _is_known_loop(match) else ""
            outcome.divergences.append(replace(fault(str(number), place, error), fallback=loop))
            outcome.counts[ENDLESS] += bool(loop)
            break
        except (ArmFault, DriverFault) as error:
            outcome.divergences.append(fault(str(number), place, error))
            break
        outcome.counts["orders"] += len(orders)
        outcome.counts["items"] += sum(order.kind == "item" for order in orders)
        for skill in match.stage.deeds.performed if orders else ():
            outcome.counts[f"skill {skill}"] += 1
        if differences:
            outcome.divergences.append(Divergence(str(number), place, differences))
            break
    outcome.counts["battles"] += 1
    outcome.counts[f"log {match.longest_log}"] += 1
    outcome.counts.update(match.counts)
    return outcome


def play_battles(match: Match, numbers: range, narrate=lambda _: None) -> Outcome:
    meter = ConditionMeter(match)
    outcome = Outcome()
    for number in numbers:
        outcome.absorb(play_battle(match, number, narrate))
    outcome.counts.update(meter.collect())
    return outcome
