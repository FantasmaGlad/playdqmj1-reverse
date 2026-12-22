from __future__ import annotations

from collections.abc import Iterator

from harness.battle.match import Match
from harness.battle.model import Mode, Order
from harness.battle.rules.cast import (
    Skill,
    Trait,
    afflict,
    attack,
    cast,
    defend,
    fighter,
    give,
    is_down,
    level,
    lost_hp,
    on_self,
    once,
    versus,
)
from harness.battle.rules.script import Case, Rule, Until

AIMED_AT_FOES, AIMED_AT_ALLIES = 2, 1
SUBJECT_TO_TENSION = (
    Skill.ATTACK, Skill.SPELL, Skill.BREATH, Skill.HEAL, Skill.FULL_HEAL, Skill.RAISE_ATTACK,
    Skill.SLEEP, Skill.DEFEND, Skill.LIFE_FOR_LIFE, Skill.FLAME_STRIKE, Skill.WIND, 135,
)


def _touched(seen) -> Iterator[str]:
    yield from (f"slot {slot}" for slot in (0, 1, 2, 4, 5, 6) if lost_hp(seen, slot) > 0)


def retargeting(match: Match) -> Iterator[Case]:
    skills = [
        id for id in match.catalog.supported_skills
        if match.catalog.skill(id).side in (AIMED_AT_FOES, AIMED_AT_ALLIES)
        and not match.catalog.skill(id).is_idle
    ]
    for skill in skills:
        aimed_at_foes = match.catalog.skill(skill).side == AIMED_AT_FOES
        fallen = 4 if aimed_at_foes else 1
        killer = 1 if aimed_at_foes else 4
        own = fighter(skill, wisdom=10), fighter(Skill.DEATH), fighter(Skill.SPELL, hp=300)
        foes = fighter(Skill.DEATH, hp=300), fighter(hp=300), fighter(family=8)
        yield Case(
            versus(own, foes), ((cast(0, skill, fallen),),), 4,
            (Until((cast(killer, Skill.DEATH, fallen),), is_down(fallen)),), _touched,
        )
    wild = (fighter(Skill.DEATH, Skill.SIDE_SPELL),) * 3
    own = (fighter(), fighter(), fighter())
    yield Case(
        versus(own, wild, Mode.SOLO), ((attack(4, 0), cast(5, Skill.SIDE_SPELL, 0)),), 40,
        (Until((cast(4, Skill.DEATH, 0),), is_down(0)),), _touched,
    )


def mana_costs(match: Match) -> Iterator[Case]:
    payers = [id for id in range(256) if match.catalog.skill(id).cost]
    for skill in payers:
        for traits in (0, Trait.MP_SAVER, Trait.MP_MISER):
            side = match.catalog.skill(skill).side
            target = {0: 0, 1: 1}.get(side, 4)
            own = fighter(skill, mp=77, traits=traits), fighter(mp=100)
            yield Case(
                versus(own, (fighter(hp=9_999),) * 2), ((cast(0, skill, target),),), 1, (),
                lambda seen: ["paid"] if level(seen[-1], 0, "mp") < 77 else [],
            )
    drain = once(cast(4, Skill.BURN_MP, 0), cast(5, Skill.BURN_MP, 0))
    for skill in (Skill.SPELL, Skill.SIDE_SPELL, Skill.GIVE_ALL_MP):
        target = 1 if skill == Skill.GIVE_ALL_MP else 4
        own = fighter(skill, mp=5, agility=1, tier=0), fighter(mp=50)
        foes = (fighter(Skill.BURN_MP, agility=999),) * 2
        turn = (cast(0, skill, target), cast(4, Skill.BURN_MP, 0))
        yield Case(
            versus(own, foes), (turn,), 20, (),
            lambda seen: ["unpaid"] if level(seen[-1], 0, "mp") == 0 else [],
        )
        yield Case(versus(own, foes), ((defend(1),),), 2, (drain,))


def tension(_match: Match) -> Iterator[Case]:
    for skill in SUBJECT_TO_TENSION:
        for stages in range(5):
            target = 0 if skill == Skill.DEFEND else 1 if skill in (
                Skill.HEAL, Skill.FULL_HEAL, Skill.RAISE_ATTACK
            ) else 4
            own = fighter(skill), fighter(hp=9_999)
            foes = (fighter(Skill.PSYCHE_UP_FULLY, hp=9_999),)
            setup = (once(on_self(0, Skill.PSYCHE_UP)),) * stages
            for braced in (False, True):
                braces = (once(on_self(4, Skill.PSYCHE_UP_FULLY)),) if braced else ()
                yield Case(
                    versus(own, foes), ((cast(0, skill, target),),), 4, (*setup, *braces),
                    lambda seen: [f"{level(seen[0], 0, 'tension')} to "
                                  f"{level(seen[1], 0, 'tension')}"],
                )
    for skill, name in ((Skill.SLEEP, "Sleep"), (Skill.PARALYSE, "Paralysis"),
                        (Skill.STUN, "Stun")):
        foes = (fighter(Skill.PSYCHE_UP_FULLY, tier=0),)
        yield Case(
            versus((fighter(skill),), foes), ((cast(0, skill, 4),),), 20,
            (once(on_self(4, Skill.PSYCHE_UP_FULLY)),),
            lambda seen, name=name: ["lost to an ailment"] if level(seen[-1], 4, name) and not
            level(seen[-1], 4, "tension") else [],
        )


def end_of_action(_match: Match) -> Iterator[Case]:
    healers = Trait.HP_RECOVERY | Trait.MP_RECOVERY
    for skill in (Skill.POISON, Skill.ENVENOM):
        for hp in (100, 900):
            for traits in (0, healers):
                own = fighter(Skill.REGENERATE, Skill.SPELL, hp=hp, traits=traits, tier=0)
                foe = fighter(skill, Skill.SHARED_WOUND)
                yield Case(
                    versus((own, fighter()), (foe,)),
                    ((cast(0, Skill.SPELL, 4),), *((defend(0),),) * 6), 3,
                    (afflict(4, skill, 0, "Poison"), once(on_self(0, Skill.REGENERATE))),
                    lambda seen: ["recovered"] if level(seen[-1], 0, "mp") >= level(
                        seen[0], 0, "mp") else ["spent"],
                )
    for skill, name in (
        (Skill.RAISE_ATTACK, "Attack"), (Skill.RAISE_DEFENSE, "Defense"),
        (Skill.RAISE_AGILITY, "Agility"), (Skill.RAISE_WISDOM, "Wisdom"),
    ):
        for target in (0, 1):
            yield Case(
                versus((fighter(skill),) * 2, (fighter(),)),
                ((cast(0, skill, target),), *((defend(target),),) * 8), 6, (),
                lambda seen, name=name, target=target: ["worn off"] if level(
                    seen[1], target, name) and not level(seen[-1], target, name) else [],
            )


def whole_turn(_match: Match) -> Iterator[Case]:
    strikers = tuple(
        fighter(Skill.SPELL, Skill.HEAL, agility=agility) for agility in (90, 100, 110)
    )
    slow, fast = 1 << 7, 1 << 8
    for traits in (0, slow, fast):
        for weapon in (0, 118, 119, 123, 124, 125):
            foes = (fighter(Skill.COUNTER, traits=traits, hp=300), fighter(hp=60), fighter())
            own = strikers[0], strikers[1], fighter(Skill.LEAVE, weapon=weapon, traits=traits)
            turn: tuple[Order, ...] = (
                cast(0, Skill.SPELL, 5), attack(1, 5), attack(2, 4), attack(4, 0),
                defend(5), attack(6, 1), give(3, 1, 0), give(7, 1, 4),
            )
            yield Case(
                versus(own, foes, items=({1: 9}, {1: 9})), (turn, turn), 8, (),
                lambda seen: ["struck down"] if is_down(5)(seen[-1]) else [],
            )
    own = fighter(Skill.LEAVE), fighter(Skill.LEAVE), fighter()
    yield Case(
        versus(own, own), ((on_self(0, Skill.LEAVE), attack(4, 0)), (attack(1, 4), attack(4, 1))),
        12,
    )
    own = fighter(Skill.MEMORIZE), fighter(Skill.SPELL), fighter(Skill.SLEEP)
    foes = fighter(Skill.BREATH), fighter(Skill.SIDE_SPELL), fighter()
    turn = on_self(0, Skill.MEMORIZE), cast(4, Skill.BREATH, 0), cast(5, Skill.SIDE_SPELL, 0)
    yield Case(
        versus(own, foes), (turn, (cast(1, Skill.SPELL, 4),)), 20, (),
        lambda seen: ["learned"] if seen[-1]["0.learned"] != "0" else [],
    )


def last_fall(_match: Match) -> Iterator[Case]:
    lone = fighter(Skill.SACRIFICE, tier=0, hp=40),
    for mode in Mode:
        for actor, target in ((0, 4), (4, 0)):
            for skill in (Skill.SACRIFICE, Skill.ATTACK):
                yield Case(
                    versus(lone, lone, mode), ((cast(actor, skill, target),),), 12, (),
                    lambda seen: [f"winner {seen[-1].get('winner', 'unseen')}"],
                )


RULES = (
    Rule("retargeting", retargeting, ("slot 5", "slot 6", "slot 1")),
    Rule("mana_costs", mana_costs, ("paid", "unpaid")),
    Rule("tension", tension, ("4 to 0", "4 to 4", "0 to 0", "lost to an ailment")),
    Rule("end_of_action", end_of_action, ("recovered", "worn off")),
    Rule("whole_turn", whole_turn, ("struck down", "learned")),
    Rule("last_fall", last_fall, (
        "winner 0", "winner 1", "winner draw", "winner unseen",
    )),
)
