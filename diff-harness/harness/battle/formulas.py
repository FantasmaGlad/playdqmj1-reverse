from __future__ import annotations

from random import Random

from harness.arm.addresses import Battle as BattleField
from harness.arm.addresses import COMBATANT_SIZE, Combatant, Data, Player, Routine
from harness.arm.machine import ArmFault
from harness.battle import snapshot
from harness.battle.match import Match
from harness.battle.model import Battle, Fighter, Mode, Order, complete
from harness.core.driver import DriverFault
from harness.report import Difference, Divergence, Outcome, compare, fault

SKILL_VECTORS = 24_000
SCOUT_VECTORS = 2_400
MODES = tuple(Mode)
WEAPONS = (0, 0, 0, 96, 100, 104, 109, 114, 118, 119, 123, 124, 125, 134)
UNARMED = (0,)
EDGES = (0, 1, 2, 3, 7, 8, 15, 16, 998, 999)
STEALING_FORMULAS = frozenset((105, 106))
SCOUTED_SLOT = 4


def _attribute(random: Random, least: int = 0) -> int:
    value = random.choice(EDGES) if random.random() < 0.15 else random.randint(0, 999)
    return max(value, least)


def _fighter(random: Random, known: tuple[int, ...], weapons: tuple[int, ...]) -> Fighter:
    tier = random.randint(0, 7)
    return Fighter(
        level=random.randint(1, 99), hp=random.choice((random.randint(1, 999), 9_999)),
        mp=random.randint(200, 999), attack=_attribute(random), defense=_attribute(random, 1),
        agility=_attribute(random), wisdom=_attribute(random), family=random.randint(0, 9),
        weapon=random.choice(weapons), traits=random.choice((0, random.getrandbits(27))),
        resistances=tuple(random.choice((tier, random.randint(0, 7))) for _ in range(28)),
        skills=known,
    )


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
        tuple(_fighter(random, known, WEAPONS) for _ in range(random.randint(1, 3))) for _ in range(2)
    )
    seed = random.getrandbits(32), random.getrandbits(32)
    battle = Battle(teams, mode, seed)
    side = actor >> 2 if catalog.skill(id).side in (0, 1) else 1 - (actor >> 2)
    member = random.randrange(len(teams[side]))
    target = actor if catalog.skill(id).side == 0 else side * 4 + member
    return battle, Order(actor, target, id)


def play_skill_vector(match: Match, number: int, narrate) -> tuple[Difference, ...]:
    battle, order = _skill_vector(match, number)
    match.start(battle)
    standing = match.stage.standing_members(0) + match.stage.standing_members(1)
    differences = match.play(*complete((order,), standing))
    narrate(f"{battle.request()}\n{order.request()}\n{match.events()}")
    return differences


def play_scout_vector(match: Match, number: int, narrate) -> tuple[Difference, ...]:
    random = Random(f"scout {number}")
    machine = match.stage.machine
    party = tuple(_fighter(random, (), UNARMED) for _ in range(random.randint(1, 3)))
    prey = _fighter(random, (), UNARMED)
    rate = random.choice((0, 255, random.randint(1, 254)))
    mode = random.choice(MODES)
    battle = Battle((party, (prey,)), mode, (random.getrandbits(32), random.getrandbits(32)))
    owned = random.choice((0, random.randint(1, 99)))
    match.start(battle)
    machine.w8(Data.COMBATANTS + SCOUTED_SLOT * COMBATANT_SIZE + Combatant.SCOUT_RATE, rate)
    machine.w8(Data.PLAYER + Player.MONSTER_COUNT, owned)
    chance = _arm_scout(match, len(party))
    called = " ".join(map(str, range(len(party))))
    reply = match.driver.fields(f"scout {SCOUTED_SLOT} {rate} {owned} {called}")
    narrate(f"{battle.request()}\nrate {rate}, {owned} owned: {reply}")
    return compare(chance | snapshot.generators(machine), reply)


def _arm_scout(match: Match, party: int) -> dict[str, str]:
    machine, field = match.stage.machine, Data.BATTLE
    total = 0
    machine.w8(field + BattleField.SCOUT_TARGET, SCOUTED_SLOT)
    for slot in range(party):
        machine.w8(field + BattleField.ACTOR, slot)
        machine.w8(field + BattleField.TARGET, SCOUTED_SLOT)
        damage = machine.call(Routine.PHYSICAL_BLOW, SCOUTED_SLOT)
        total += machine.call(Routine.SCOUT_SHARE, damage) & 0xFFFF
    total = min(total, 10_000)
    machine.w16(field + BattleField.SCOUT_CHANCE, total)
    machine.w8(field + BattleField.SCOUT_CALLS, 2)
    succeeded = machine.call(Routine.SCOUT_ROLL, 0)
    return {"chance": str(total), "succeeded": str(succeeded)}


VECTORS = {"skill": (SKILL_VECTORS, play_skill_vector), "scout": (SCOUT_VECTORS, play_scout_vector)}


def play_vectors(match: Match, kind: str, numbers: range, narrate=lambda _: None) -> Outcome:
    _, play = VECTORS[kind]
    outcome = Outcome()
    match.counts.clear()
    for number in numbers:
        case = f"{kind}:{number}"
        try:
            differences = play(match, number, narrate)
        except (ArmFault, DriverFault) as error:
            outcome.divergences.append(fault(case, "vector", error))
            continue
        outcome.counts[f"{kind}_vectors"] += 1
        if differences:
            outcome.divergences.append(Divergence(case, "vector", differences))
    outcome.counts["lowest_wit_only"] = match.counts["lowest_wit_only"]
    return outcome
