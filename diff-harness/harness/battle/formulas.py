from __future__ import annotations

from random import Random

from harness.battle.match import Match
from harness.battle.model import Battle, Mode, Order, complete
from harness.battle.vectors import Narrate, random_fighter, random_seed
from harness.report import Difference

SKILL_VECTORS = 24_000
DUE_ACTIONS = 99_423
MODES = tuple(Mode)
STEALING_FORMULAS = frozenset((105, 106))


def _skill_vector(match: Match, number: int) -> tuple[Battle, Order]:
    random = Random(f"formula {number}")
    catalog = match.catalog
    active = [id for id in catalog.supported_skills if not catalog.skill(id).is_idle]
    id = active[number % len(active)]
    modes = MODES[1:] if catalog.skill(id).formula in STEALING_FORMULAS else MODES
    mode = modes[number // len(active) % len(modes)]
    known = (id,) if id else ()
    actor = random.choice((0, 4))
    teams = tuple(
        tuple(random_fighter(random, known) for _ in range(random.randint(1, 3)))
        for _ in range(2)
    )
    battle = Battle(teams, mode, random_seed(random))
    side = actor >> 2 if catalog.skill(id).side in (0, 1) else 1 - (actor >> 2)
    member = random.randrange(len(teams[side]))
    target = actor if catalog.skill(id).side == 0 else side * 4 + member
    return battle, Order(actor, target, id)


def play_skill_vector(match: Match, number: int, narrate: Narrate) -> tuple[Difference, ...]:
    battle, order = _skill_vector(match, number)
    match.start(battle)
    standing = match.stage.standing_members(0) + match.stage.standing_members(1)
    differences = match.play(*complete((order,), standing))
    narrate(f"{battle.request()}\n{order.request()}\n{match.events()}")
    return differences
