from __future__ import annotations

from collections.abc import Callable
from random import Random

from harness.arm.machine import ArmFault
from harness.battle.match import Match
from harness.battle.model import Fighter
from harness.core.driver import DriverFault
from harness.report import Difference, Divergence, Outcome, fault

WEAPONS = (0, 0, 0, 96, 100, 104, 109, 114, 118, 119, 123, 124, 125, 134)
EDGES = (0, 1, 2, 3, 7, 8, 15, 16, 998, 999)

Narrate = Callable[[str], None]
Play = Callable[[Match, int, Narrate], tuple[Difference, ...]]


def _attribute(random: Random, least: int = 0) -> int:
    value = random.choice(EDGES) if random.random() < 0.15 else random.randint(0, 999)
    return max(value, least)


def random_fighter(random: Random, known: tuple[int, ...] = ()) -> Fighter:
    tier = random.randint(0, 7)
    return Fighter(
        level=random.randint(1, 99), hp=random.choice((random.randint(1, 999), 9_999)),
        mp=random.randint(200, 999), attack=_attribute(random), defense=_attribute(random, 1),
        agility=_attribute(random), wisdom=_attribute(random), family=random.randint(0, 9),
        weapon=random.choice(WEAPONS), traits=random.choice((0, random.getrandbits(27))),
        resistances=tuple(random.choice((tier, random.randint(0, 7))) for _ in range(28)),
        skills=known,
    )


def random_seed(random: Random) -> tuple[int, int]:
    return random.getrandbits(32), random.getrandbits(32)


def play_vectors(
    match: Match, kind: str, play: Play, numbers: range, narrate: Narrate
) -> Outcome:
    outcome = Outcome()
    match.counts.clear()
    for number in numbers:
        case = f"{kind}:{number}"
        try:
            differences = play(match, number, narrate)
        except (ArmFault, DriverFault) as error:
            outcome.divergences.append(fault(case, "vector", error))
            continue
        outcome.counts["vectors"] += 1
        outcome.divergences += match.departed(case, "vector")
        if differences:
            outcome.divergences.append(Divergence(case, "vector", differences))
    outcome.counts.update(match.counts)
    return outcome
