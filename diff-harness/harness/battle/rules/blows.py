from __future__ import annotations

from collections.abc import Iterator

from harness.battle.match import Match
from harness.battle.rules.cast import (
    Skill,
    Trait,
    afflict,
    attack,
    cast,
    defend,
    fighter,
    lost_hp,
    once,
    versus,
)
from harness.battle.rules.script import Case, Rule

PHYSICAL_FORMULAS = frozenset((0, *range(80, 97), 100, 103, *range(104, 118), 144, 174))
SHARP_WEAPONS = (0, 96, 100, 104, 109, 114, 125)
AGILITIES = (50, 100, 149, 150, 199, 200, 250, 300, 400, 600, 601)
HUNTED = ((99, 2), (100, 8), (98, 0))


def critical_chance(_match: Match) -> Iterator[Case]:
    foe = fighter(hp=9_999, defense=300)
    for weapon in SHARP_WEAPONS:
        for traits in (0, Trait.CRITICAL_MASTER, Trait.CRITICAL_MASTER | Trait.LAST_STAND):
            striker = fighter(Skill.SHARED_WOUND, weapon=weapon, traits=traits)
            wounded = (once(cast(0, Skill.SHARED_WOUND, 4)),) if traits & Trait.LAST_STAND else ()
            yield Case(
                versus((striker,), (foe,)), ((attack(0, 4),),), 70, wounded,
                lambda seen: ["critical"] if lost_hp(seen, 4) > 100 else ["ordinary"],
            )
    for skill in (Skill.RAISE_ATTACK, Skill.CRITICAL_WARD):
        caster = 0 if skill == Skill.RAISE_ATTACK else 4
        yield Case(
            versus((fighter(skill),), (fighter(skill, hp=9_999),)), ((attack(0, 4),),), 40,
            (once(cast(caster, skill, 0)),),
        )


def critical_damage(_match: Match) -> Iterator[Case]:
    lucky = {"weapon": 114, "traits": Trait.CRITICAL_MASTER}
    for tier in (0, 1, 3, 5, 6, 7):
        for skill in (Skill.ATTACK, Skill.FLAME_STRIKE, 85):
            for guarded in (False, True):
                turn = (cast(0, skill, 4), *((defend(4),) if guarded else ()))
                yield Case(
                    versus((fighter(skill, **lucky),), (fighter(tier=tier, hp=9_999),)), (turn,),
                    24, (), lambda seen: ["critical"] if lost_hp(seen, 4) > 150 else ["ordinary"],
                )


def dodging(_match: Match) -> Iterator[Case]:
    for agility in AGILITIES:
        for own, theirs, veiled in ((0, 0, False), (0, 1, False), (64, 1, False), (0, 0, True)):
            striker = fighter(Skill.FLAME_STRIKE, traits=own)
            dodger = fighter(Skill.DODGE, agility=agility, traits=theirs, hp=9_999)
            setup = (afflict(4, Skill.DODGE, 4, "Dodge"),) if veiled else ()
            yield Case(
                versus((striker,), (dodger,)), ((cast(0, Skill.FLAME_STRIKE, 4),),), 40, setup,
                lambda seen: ["dodged"] if lost_hp(seen, 4) == 0 else ["hit"],
            )


def physical_skills(match: Match) -> Iterator[Case]:
    skills = [id for id in range(1, 256) if match.catalog.skill(id).formula in PHYSICAL_FORMULAS]
    for skill in (id for id in skills if match.catalog.skill(id).side == 2):
        for tier in (0, 1, 4, 6):
            yield Case(
                versus((fighter(skill),), (fighter(tier=tier, hp=9_999), fighter())),
                ((cast(0, skill, 4), attack(4, 0)),), 14, (),
                lambda seen: ["hit"] if lost_hp(seen, 4) else ["stopped"],
            )
    for skill, family in HUNTED:
        for traits in (0, Trait.METAL_BODY):
            for other in (family, 5):
                prey = fighter(hp=9_999, family=other, traits=traits)
                hunter = fighter(skill, traits=Trait.METAL_HUNTER)
                yield Case(versus((hunter,), (prey,)), ((cast(0, skill, 4),),), 12)


def gambles(_match: Match) -> Iterator[Case]:
    for skill in (
        Skill.RECKLESS_STRIKE, Skill.LETHAL_STRIKE, Skill.LIFE_FOR_LIFE, Skill.SHARED_WOUND,
    ):
        for tier in (0, 1, 3, 6):
            yield Case(
                versus((fighter(skill, hp=300),), (fighter(tier=tier, hp=700), fighter())),
                ((cast(0, skill, 4),),), 60, (),
                lambda seen, skill=skill: [
                    f"{skill.name} {'worked' if lost_hp(seen, 4) else 'failed'}"
                ],
            )


def group_reach(_match: Match) -> Iterator[Case]:
    foes = (fighter(tier=0, hp=250), fighter(tier=0), fighter(tier=0))
    skills = (Skill.SWEEP, Skill.SIDE_SPELL, Skill.BLIND, Skill.ICE_BREATH)
    for skill in skills:
        for fallen in (False, True):
            setup = (once(cast(1, Skill.SIDE_DEATH_CRY, 4)),) if fallen else ()
            yield Case(
                versus((fighter(skill), fighter(Skill.SIDE_DEATH_CRY)), foes),
                ((cast(0, skill, 5 if fallen else 4),),), 20, setup,
                lambda seen: [f"{sum(lost_hp(seen, slot) > 0 for slot in (4, 5, 6))} hit"],
            )
    for weapon in (125, 134):
        yield Case(
            versus((fighter(weapon=weapon),), foes), ((attack(0, 5),),), 20, (),
            lambda seen: [f"{sum(lost_hp(seen, slot) > 0 for slot in (4, 5, 6))} hit"],
        )


RULES = (
    Rule("critical_chance", critical_chance, ("critical", "ordinary")),
    Rule("critical_damage", critical_damage, ("critical", "ordinary")),
    Rule("dodging", dodging, ("dodged", "hit")),
    Rule("physical_skills", physical_skills, ("hit", "stopped")),
    Rule("gambles", gambles, tuple(
        f"{name} {result}" for name in ("RECKLESS_STRIKE", "LIFE_FOR_LIFE", "SHARED_WOUND")
        for result in ("worked", "failed")
    )),
    Rule("group_reach", group_reach, ("3 hit", "2 hit")),
)
