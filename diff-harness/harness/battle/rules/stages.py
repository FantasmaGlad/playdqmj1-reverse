from __future__ import annotations

from collections.abc import Iterator

from harness.battle.match import Match
from harness.battle.model import Order
from harness.battle.rules.cast import Skill, cast, defend, fighter, level, once, versus
from harness.battle.rules.script import Case, Rule

VALUES = (0, 1, 2, 3, 7, 100, 333, 700, 999)
RAISES = {
    "Attack": Skill.RAISE_ATTACK, "Defense": Skill.RAISE_DEFENSE,
    "Agility": Skill.RAISE_AGILITY, "Wisdom": Skill.RAISE_WISDOM,
}
LOWERS = {
    "Attack": Skill.LOWER_ATTACK, "Defense": Skill.LOWER_DEFENSE,
    "Agility": Skill.LOWER_AGILITY, "Wisdom": Skill.LOWER_WISDOM,
}
STAGE_FORMULAS = frozenset((*range(41, 57), 159))
ALLY_SIDE = 1


def _stage_seen(name: str, slot: int):
    return lambda seen: (f"{level(one, slot, name):+d}" for one in seen[1:])


def staged_stats(_match: Match) -> Iterator[Case]:
    for name, raising in RAISES.items():
        for value in VALUES:
            stats = {name.lower(): max(value, 1) if name == "Defense" else value}
            target = fighter(raising, tier=0, **stats)
            striker = fighter(LOWERS[name], raising, tier=0)
            blow = cast(1, Skill.ATTACK, 4)
            for skill, actor in ((raising, 4), (LOWERS[name], 0)):
                yield Case(
                    versus((striker, fighter()), (target,)),
                    ((cast(actor, skill, 4),), (blow,), (cast(4, Skill.ATTACK, 0),)), 6, (),
                    _stage_seen(name, 4),
                )


def _earlier_shift(skill: Skill, target: int) -> Order:
    ally = target + 1
    opponent = 5 - target
    return cast(ally if skill in RAISES.values() else opponent, skill, target)


def stage_skills(match: Match) -> Iterator[Case]:
    skills = [id for id in range(256) if match.catalog.skill(id).formula in STAGE_FORMULAS]
    for skill in skills:
        target = 0 if match.catalog.skill(skill).side == ALLY_SIDE else 4
        for earlier in (None, *RAISES.values(), *LOWERS.values()):
            known = (skill, earlier) if earlier else (skill,)
            sides = (fighter(*known, tier=0),) * 2, (fighter(*known, tier=0),) * 2
            setup = (once(_earlier_shift(earlier, target)),) * 2 if earlier else ()
            yield Case(
                versus(*sides), ((cast(0, skill, target),), (defend(target),)), 4, setup,
                lambda seen, target=target: (
                    f"{level(seen[1], target, name):+d}" for name in RAISES
                ),
            )


RULES = (
    Rule("staged_stats", staged_stats, ("+2", "-2", "+0")),
    Rule("stage_skills", stage_skills, ("+2", "+1", "+0", "-1", "-2")),
)
