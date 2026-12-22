from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from functools import partial
from random import Random
from typing import NamedTuple

from harness.battle import odds
from harness.battle.match import Match
from harness.battle.model import Battle, Fighter, Mode, seed_words
from harness.battle.rules.cast import Trait, attack, defend, fighter
from harness.battle.rules.script import seed
from harness.battle.vectors import Narrate, play_vectors, random_fighter, random_seed
from harness.report import Difference, Divergence, Outcome, compare

PREY = 4
RATE = 100
DIRECTED_VECTORS = 120
RANDOM_VECTORS = 2_400
FAMILIES = 10
FAMILY_WEAPONS = range(96, 125)
GROUP_WEAPON = 125
ORDINARY_BLOW = range(60, 81)


class Attempt(NamedTuple):
    battle: Battle
    rate: int
    owned: int
    seed: tuple[int, int]
    wounded: bool = False


class Situation(NamedTuple):
    attempts: Callable[[int], Attempt]
    count: int
    shows: Callable[[list[int]], bool]


def _directed(
    party: Callable[[int], tuple[Fighter, ...]], foes: Callable[[int], tuple[Fighter, ...]],
    wounded: bool = False,
) -> Callable[[int], Attempt]:
    def attempt(number: int) -> Attempt:
        battle = Battle((party(number), foes(number)), Mode.SOLO, seed(number))
        return Attempt(battle, RATE, number % 3, seed(number), wounded)
    return attempt


def _single(fighter: Fighter) -> Fighter:
    return replace(fighter, traits=fighter.traits & ~Trait.DOUBLE_ACTION)


def _random(number: int) -> Attempt:
    random = Random(f"scout {number}")
    party = tuple(_single(random_fighter(random)) for _ in range(random.randint(1, 3)))
    foes = tuple(random_fighter(random) for _ in range(random.randint(1, 3)))
    rate = random.choice((0, 255, random.randint(1, 254)))
    owned = random.choice((0, random.randint(1, 99)))
    battle = Battle((party, foes), random.choice(tuple(Mode)), random_seed(random))
    return Attempt(battle, rate, owned, random_seed(random))


def _slayer(number: int) -> tuple[Fighter, ...]:
    return (fighter(weapon=FAMILY_WEAPONS[number % len(FAMILY_WEAPONS)]),)


def _families(number: int) -> tuple[Fighter, ...]:
    return (fighter(family=number // len(FAMILY_WEAPONS) % FAMILIES),)


ONE, THREE = (lambda _: (fighter(),)), (lambda _: (fighter(),) * 3)
PLAIN_BATTLE = Battle(((fighter(),), (fighter(),)), Mode.SOLO)
ODDS_VECTORS = 4_000
SITUATIONS = {
    "ordinary": Situation(
        _directed(ONE, ONE), DIRECTED_VECTORS, lambda blows: max(blows, default=0) in ORDINARY_BLOW
    ),
    "party": Situation(_directed(THREE, ONE), DIRECTED_VECTORS, lambda blows: len(blows) == 3),
    "wounded": Situation(_directed(ONE, ONE, True), DIRECTED_VECTORS, bool),
    "critical": Situation(
        _directed(lambda _: (fighter(traits=Trait.CRITICAL_MASTER),), ONE), DIRECTED_VECTORS,
        lambda blows: max(blows, default=0) > ORDINARY_BLOW.stop,
    ),
    "dodged": Situation(
        _directed(lambda _: (fighter(agility=1),), lambda _: (fighter(agility=999),)),
        DIRECTED_VECTORS, lambda blows: not blows,
    ),
    "metal_body": Situation(
        _directed(ONE, lambda _: (fighter(traits=Trait.METAL_BODY),)), DIRECTED_VECTORS,
        lambda blows: 0 < max(blows, default=0) < ORDINARY_BLOW.start,
    ),
    "armed": Situation(
        _directed(_slayer, _families), len(FAMILY_WEAPONS) * FAMILIES,
        lambda blows: max(blows, default=0) > ORDINARY_BLOW.stop,
    ),
    "group_weapon": Situation(
        _directed(lambda _: (fighter(weapon=GROUP_WEAPON),), THREE), DIRECTED_VECTORS,
        bool,
    ),
    "random": Situation(_random, RANDOM_VECTORS, bool),
}


def _play_share(match: Match, number: int, narrate: Narrate) -> tuple[Difference, ...]:
    random = Random(f"share {number}")
    max_hp = random.choice((random.randint(1, 999), random.randint(1, 9_999)))
    asked = odds.ScoutOdds(
        damage=random.choice((0, random.randint(1, 60), random.randint(1, 9_999))),
        rate=random.choice((0, 255, *(random.randint(1, 254) for _ in range(4)))),
        owned=random.choice((0, 0, random.randint(1, 99))), initial_hp=max_hp,
        hp=random.randint(1, max_hp), max_hp=max_hp,
        foe_attack=random.randint(0, 999), attack=random.randint(1, 999),
    )
    match.start(PLAIN_BATTLE)
    narrate(str(asked))
    expected = {"share": str(odds.share(match.stage.machine, asked))}
    return compare(expected, match.driver.fields(f"share {' '.join(map(str, asked))}"))


def _play_roll(match: Match, number: int, narrate: Narrate) -> tuple[Difference, ...]:
    random = Random(f"roll {number}")
    chance = random.choice((random.randint(0, 10_000), random.randint(9_890, 10_000)))
    mode = random.choice(tuple(Mode))
    start = random_seed(random)
    match.start(replace(PLAIN_BATTLE, mode=mode, seed=start))
    narrate(f"chance {chance}, mode {mode}, seed {start}")
    request = f"roll {chance} {int(mode.synced)} {seed_words(mode, start)}"
    return compare(odds.roll(match.stage.machine, chance), match.driver.fields(request))


def _play_attempt(
    match: Match, number: int, narrate: Narrate, situation: Situation
) -> tuple[Difference, ...]:
    attempt = situation.attempts(number)
    match.start(attempt.battle)
    if attempt.wounded and (differences := match.play(attack(0, PREY), defend(PREY))):
        return differences
    differences = match.scout(PREY, attempt.rate, attempt.owned, attempt.seed)
    blows = [abs(int(amount)) for amount in match.stage.deeds.amounts]
    match.counts["shown"] += situation.shows(blows)
    narrate(f"{attempt.battle.request()}\nblows {blows}: {match.seen}")
    return differences


ODDS = {"share": _play_share, "roll": _play_roll}
KINDS = {
    **{kind: situation.count for kind, situation in SITUATIONS.items()},
    **dict.fromkeys(ODDS, ODDS_VECTORS),
}


def play_situation(
    match: Match, kind: str, numbers: range, narrate: Narrate = lambda _: None
) -> Outcome:
    if kind in ODDS:
        return play_vectors(match, kind, ODDS[kind], numbers, narrate)
    situation = SITUATIONS[kind]
    play = partial(_play_attempt, situation=situation)
    outcome = play_vectors(match, kind, play, numbers, narrate)
    if len(numbers) > 1 and not outcome.counts["shown"]:
        never = Difference(kind, "at least once", "never")
        outcome.divergences.append(Divergence(kind, "witness", (never,)))
    return outcome
