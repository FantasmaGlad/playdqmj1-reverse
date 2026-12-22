from __future__ import annotations

from collections.abc import Iterator

from harness.battle.match import Match
from harness.battle.model import Mode
from harness.battle.rules.cast import (
    Skill,
    afflict,
    attack,
    cast,
    fighter,
    give,
    holds,
    is_down,
    level,
    on_self,
    once,
    versus,
)
from harness.battle.rules.script import Case, Rule, Until

HEALING_FORMULAS = frozenset(range(29, 34))
MANA_FORMULAS = frozenset((34, 35, 60, 152))
REVIVAL_FORMULAS = frozenset((36, 37, 38))
ITEMS = range(19)
SINGLE_USE = 9


def _recovered(slot: int):
    def shown(seen) -> Iterator[str]:
        before, after = seen[-2], seen[-1]
        if after[f"{slot}.alive"] > before[f"{slot}.alive"]:
            yield "revived"
        if level(after, slot, "hp") > level(before, slot, "hp"):
            yield "healed"
        if level(after, slot, "mp") > level(before, slot, "mp"):
            yield "refilled"
        yield "done"
    return shown


def _fall(target: int) -> Until:
    return Until((cast(4, Skill.DEATH, target),), is_down(target))


def revival(match: Match) -> Iterator[Case]:
    skills = [id for id in range(256) if match.catalog.skill(id).formula in REVIVAL_FORMULAS]
    for skill in skills:
        for hp in (400, 401, 999):
            own = fighter(skill, hp=900), fighter(hp=hp), fighter()
            foe = fighter(Skill.DEATH, Skill.SHARED_WOUND)
            for fallen in (True, False):
                setup = (once(cast(4, Skill.SHARED_WOUND, 2)),) + ((_fall(1),) if fallen else ())
                yield Case(versus(own, (foe,)), ((cast(0, skill, 1),),), 30, setup, _recovered(1))
    for skill in (Skill.HEAL, Skill.SIDE_HEAL, Skill.CURE_POISON, Skill.CURE_BODY):
        own = fighter(skill), fighter(), fighter()
        foe = fighter(Skill.DEATH, Skill.SHARED_WOUND)
        setup = once(cast(4, Skill.SHARED_WOUND, 2)), _fall(1)
        yield Case(versus(own, (foe,)), ((cast(0, skill, 1),),), 8, setup)


def healing_skills(match: Match) -> Iterator[Case]:
    healing = [id for id in range(256) if match.catalog.skill(id).formula in HEALING_FORMULAS]
    foe = fighter(Skill.SHARED_WOUND, Skill.PSYCHE_UP, hp=9_999)
    for skill in healing:
        for mode in (Mode.ARENA, Mode.SOLO):
            for tense in (False, True):
                own = fighter(skill, hp=9_999), fighter(skill, hp=9_999), fighter(hp=40)
                hurt = once(cast(4, Skill.SHARED_WOUND, 0)), once(cast(4, Skill.SHARED_WOUND, 1))
                setup = hurt + ((once(on_self(0, Skill.PSYCHE_UP)),) if tense else ())
                target = 0 if match.catalog.skill(skill).side == 0 else 1
                yield Case(
                    versus(own, (foe,), mode), ((cast(0, skill, target),),), 12, setup,
                    _recovered(target),
                )
    mana = [id for id in range(256) if match.catalog.skill(id).formula in MANA_FORMULAS]
    for skill in mana:
        own = fighter(skill, Skill.SPELL, mp=77), fighter(Skill.SPELL, mp=50)
        for foe_mp in (7, 30, 900):
            foes = (fighter(tier=0, mp=foe_mp),)
            target = 1 if match.catalog.skill(skill).side == 1 else 4
            setup = (once(cast(0, Skill.SPELL, 4), cast(1, Skill.SPELL, 4)),)
            yield Case(
                versus(own, foes), ((cast(0, skill, target),),), 20, setup,
                _recovered(1 if target == 1 else 0),
            )


def items(match: Match) -> Iterator[Case]:
    foe = fighter(
        Skill.SHARED_WOUND, Skill.BURN_MP, Skill.PARALYSE, Skill.POISON, Skill.CONFUSE,
        Skill.WEAKEN, Skill.DEATH,
    )
    ally = fighter(mp=300)
    hurt = once(cast(4, Skill.SHARED_WOUND, 1)), Until(
        (cast(4, Skill.BURN_MP, 1),), lambda seen: level(seen, 1, "mp") < 300
    )
    states = (
        hurt,
        (*hurt, afflict(4, Skill.PARALYSE, 1, "Paralysis")),
        (afflict(4, Skill.POISON, 1, "Poison"), Until(
            (cast(4, Skill.CONFUSE, 1),), holds((1, "Poison"), (1, "Confusion"))
        )),
        (once(cast(4, Skill.WEAKEN, 0)),),
        (_fall(1),),
    )
    for item in ITEMS:
        for setup in states:
            battle = versus((ally,) * 3, (foe,), items=({item: SINGLE_USE}, {}))
            yield Case(battle, ((give(3, item, 1), attack(0, 4)),), 8, setup, _recovered(1))


def two_step_skills(_match: Match) -> Iterator[Case]:
    own = (
        fighter(Skill.PREPARE_REVIVAL, Skill.PREPARE_HEALING), fighter(hp=500),
        fighter(hp=700),
    )
    foe = fighter(Skill.DEATH, Skill.SHARED_WOUND)
    prepared = afflict(0, Skill.PREPARE_REVIVAL, 0, "PreparedRevival")
    yield Case(
        versus(own, (foe,)), ((attack(0, 4),),), 40, (prepared, _fall(1)), _recovered(1),
    )
    yield Case(
        versus(own, (foe,)), ((cast(4, Skill.DEATH, 1),), (attack(0, 4),)), 40, (prepared,),
        _recovered(1),
    )
    hurt = once(cast(4, Skill.SHARED_WOUND, 1)), once(cast(4, Skill.SHARED_WOUND, 2))
    yield Case(
        versus(own, (foe,)), ((on_self(0, Skill.PREPARE_HEALING),), (attack(0, 4),)), 60, hurt,
        _recovered(1),
    )


RULES = (
    Rule("revival", revival, ("revived", "done")),
    Rule("healing_skills", healing_skills, ("healed", "refilled")),
    Rule("items", items, ("revived", "healed", "refilled")),
    Rule("two_step_skills", two_step_skills, ("revived", "healed")),
)
