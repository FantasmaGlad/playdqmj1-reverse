from __future__ import annotations

from collections.abc import Iterator

from harness.battle.match import Match
from harness.battle.model import RESISTANCE_COUNT, Mode
from harness.battle.rules.cast import (
    Skill,
    afflict,
    cast,
    defend,
    fighter,
    is_down,
    lost_hp,
    on_self,
    once,
    versus,
)
from harness.battle.rules.script import Case, Rule

TABLE_FORMULAS = frozenset((*range(2, 26), *range(69, 77), *range(118, 130)))
LEVEL_FORMULAS = frozenset((77, 98, 99, *range(130, 142)))
WISDOMS = (0, 120, 400, 999)
DEATH = 13


def _skills(match: Match, formulas: frozenset[int]) -> list[int]:
    return [id for id in range(256) if match.catalog.skill(id).formula in formulas]


def _hurt_or_not(seen) -> list[str]:
    return ["hurt" if lost_hp(seen, 4) else "unhurt"]


def table_powers(match: Match) -> Iterator[Case]:
    for skill in _skills(match, TABLE_FORMULAS):
        for shift in (None, Skill.FORTIFY, Skill.WEAKEN):
            for triple in ((0, 1, 2), (3, 4, 5), (6, 7, 1)):
                own = fighter(skill, Skill.WEAKEN, hp=9_999)
                foes = tuple(fighter(Skill.FORTIFY, tier=tier, hp=9_999) for tier in triple)
                caster = 4 if shift == Skill.FORTIFY else 0
                setup = (once(cast(caster, shift, 4)),) if shift else ()
                yield Case(versus((own,), foes), ((cast(0, skill, 4),),), 2, setup, _hurt_or_not)
        for wisdom in WISDOMS:
            pair = (fighter(skill, wisdom=wisdom, hp=9_999),), (fighter(skill, wisdom=wisdom,
                                                                       hp=9_999),)
            for actor, target in ((0, 4), (4, 0)):
                yield Case(versus(*pair, Mode.SOLO), ((cast(actor, skill, target),),), 1)


def _yielding(tier: int) -> tuple[int, ...]:
    return tuple(0 if element == DEATH else tier for element in range(RESISTANCE_COUNT))


def _hurt_at(tier: int):
    return lambda seen: [f"tier {tier} {_hurt_or_not(seen)[0]}"]


def weakened_powers(match: Match) -> Iterator[Case]:
    for weakening in (Skill.WEAKEN, Skill.WEAKEN_MORE):
        for tier in range(8):
            foes = (fighter(resistances=_yielding(tier), hp=9_999),) * 3
            for skill in _skills(match, TABLE_FORMULAS):
                own = fighter(skill, weakening, hp=9_999)
                setup = (afflict(0, weakening, 4, "WeakenedResistance"),)
                turn = (cast(0, skill, 4),)
                yield Case(versus((own,), foes), (turn,), 1, setup, _hurt_at(tier))


def level_powers(match: Match) -> Iterator[Case]:
    for skill in _skills(match, LEVEL_FORMULAS):
        for own_level in (1, 20, 99):
            for tier in (0, 1, 4, 5):
                foes = (fighter(tier=tier, hp=9_999),) * 3
                yield Case(
                    versus((fighter(skill, level=own_level),), foes), ((cast(0, skill, 4),),), 8,
                    (), _hurt_or_not,
                )


def sudden_death(_match: Match) -> Iterator[Case]:
    for skill in (Skill.DEATH, Skill.SIDE_DEATH, Skill.SIDE_DEATH_CRY, Skill.SACRIFICE):
        for triple in ((0, 1, 2), (3, 4, 5), (6, 7, 0)):
            foes = tuple(fighter(tier=tier, hp=hp) for tier, hp in zip(triple, (900, 203, 1)))
            yield Case(
                versus((fighter(skill), fighter()), foes), ((cast(0, skill, 4),),), 60, (),
                lambda seen: ("dead" if is_down(slot)(seen[-1]) else
                              "wounded" if lost_hp(seen, slot) else "spared" for slot in (4, 5, 6)),
            )


def breath_barrier(_match: Match) -> Iterator[Case]:
    for skill in (Skill.BREATH, Skill.ICE_BREATH, Skill.SPELL, Skill.FLAME_STRIKE):
        for casts in range(4):
            for guarded in (False, True):
                own, foe = fighter(skill), fighter(Skill.BARRIER, hp=9_999)
                setup = (once(on_self(4, Skill.BARRIER)),) * casts
                turn = (cast(0, skill, 4), *((defend(4),) if guarded else ()))
                yield Case(versus((own,), (foe,)), (turn,), 8, setup, _hurt_or_not)


def deep_breath(_match: Match) -> Iterator[Case]:
    breather = fighter(Skill.DEEP_BREATH, Skill.BREATH, Skill.SPELL)
    setup = (afflict(0, Skill.DEEP_BREATH, 0, "DeepBreath"),)
    foes = (fighter(hp=9_999),) * 3
    for skill in (Skill.BREATH, Skill.SPELL, Skill.DEFEND):
        target = 0 if skill == Skill.DEFEND else 4
        turns = ((cast(0, skill, target),), (cast(0, Skill.BREATH, 4),))
        yield Case(versus((breather,), foes), turns, 30, setup, _hurt_or_not)


RULES = (
    Rule("table_powers", table_powers, ("hurt", "unhurt")),
    Rule("weakened_powers", weakened_powers, tuple(f"tier {tier} hurt" for tier in range(6))),
    Rule("level_powers", level_powers, ("hurt", "unhurt")),
    Rule("sudden_death", sudden_death, ("dead", "wounded", "spared")),
    Rule("breath_barrier", breath_barrier, ("hurt",)),
    Rule("deep_breath", deep_breath, ("hurt",)),
)
