from __future__ import annotations

from collections.abc import Iterator
from random import Random

from harness.battle.match import Match
from harness.battle.model import INSTINCTS, RESISTANCE_COUNT, Battle, Fighter, Mode, Order
from harness.battle.rules.cast import Skill, Trait, fighter, on_self
from harness.battle.rules.script import Case, Rule

WISDOMS = (10, 200, 500, 800, 900)
CROWDS = 4
STANCES = (
    Skill.SHROUD, Skill.COUNTER, Skill.BRACE, Skill.BULWARK, Skill.WARD, Skill.MIRROR, Skill.DODGE,
    Skill.DEEP_BREATH, Skill.INTERCEPT, Skill.PSYCHE_UP,
)
STEALING = frozenset((110, 111))
KNOWLEDGE = (1, 5, 29, 32, 39, 42, 60, 72, 79, 158, 162)
KILLER, SACRIFICE = 999, 1
OWN, ALLY = 0, 1


def _member(random: Random, stance: int) -> Fighter:
    hp = random.choice((random.randint(1, 120), random.randint(300, 999), 700))
    tier = random.randint(0, 7)
    return fighter(
        stance, *random.sample(KNOWLEDGE, random.randint(0, 4)), hp=hp,
        mp=random.choice((0, 40, random.randint(1, 900))), family=random.choice((2, 8, 5)),
        defense=random.choice((1, 100, random.randint(1, 999))),
        attack=random.choice((0, 200, random.randint(0, 999))),
        agility=random.choice((0, 100, random.randint(0, 500))),
        wisdom=random.choice((0, 100, random.randint(0, 999))),
        traits=random.choice((0, 0, Trait.METAL_BODY)),
        resistances=tuple(
            random.choice((tier, random.randint(0, 7))) for _ in range(RESISTANCE_COUNT)
        ),
    )


def _crowd(random: Random, match: Match, skill: int, column: int, wild: bool) -> Case:
    side = match.catalog.skill(skill).side
    own, own_side = (4, 1) if wild else (0, 0)
    fallen_side = own_side if side in (OWN, ALLY) else 1 - own_side
    actor = fighter(
        skill, wisdom=700 if wild else WISDOMS[column], instinct=column if wild else 0,
        mp=999, agility=0, attack=random.choice((100, 400)), level=random.randint(1, 99),
        weapon=random.choice((0, 0, 118)),
    )
    stances = [random.choice(STANCES) for _ in range(6)]
    crowd = [[_member(random, stances[half * 3 + place]) for place in range(3)]
             for half in range(2)]
    crowd[own_side][2] = actor
    crowd[fallen_side][0] = fighter(hp=SACRIFICE, defense=1, agility=0)
    killer = 1
    crowd[1 - fallen_side][killer] = fighter(attack=KILLER, agility=KILLER, weapon=0)
    victim = fallen_side * 4
    orders = [
        on_self(half * 4 + place, stances[half * 3 + place])
        for half in range(2) for place in range(3)
    ]
    orders[(1 - fallen_side) * 3 + killer] = Order((1 - fallen_side) * 4 + killer, victim, 0)
    orders[fallen_side * 3] = on_self(victim, Skill.PSYCHE_UP)
    orders[own_side * 3 + 2] = Order(own + 2, own + 2 if side == OWN else victim, skill)
    mode = Mode.SOLO if wild else random.choice((Mode.ARENA, Mode.WIFI_SYNCED))
    seed = random.randint(0, 1_000), random.getrandbits(32)
    return Case(
        Battle(tuple(map(tuple, crowd)), mode, seed), turns=(tuple(orders),), seeds=1,
    )


def fallen_target(match: Match) -> Iterator[Case]:
    for skill in match.catalog.active_skills:
        for wild, columns in ((False, range(len(WISDOMS))), (True, range(INSTINCTS))):
            if wild and skill in STEALING:
                continue
            for column in columns:
                for crowd in range(CROWDS):
                    random = Random(f"aim {skill} {wild} {column} {crowd}")
                    yield _crowd(random, match, skill, column, wild)


RULES = (Rule("fallen_target", fallen_target, ()),)
