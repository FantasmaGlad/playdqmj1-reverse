from __future__ import annotations

from collections.abc import Iterator

from harness.battle.match import Match
from harness.battle.minds import INTEL_TABLE, without_other_conditions
from harness.battle.model import Battle, Mode
from harness.battle.rules.cast import Skill, Trait, afflict, cast, fighter, on_self, once, versus
from harness.battle.rules.script import Case, Question, Rule, Until

WITS = (10, 200, 500, 800, 900)
TACTICS = range(4)
BOLD_TACTICS = 0, 1
MAX_WISDOM = 999
INSTINCTS = range(3)


def _answerable(match: Match) -> dict[str, bytes]:
    flags = match.driver.ask("conditions")
    return {INTEL_TABLE: without_other_conditions(match.tables[INTEL_TABLE], flags)}


def _situations() -> Iterator[tuple[Battle, tuple[Until, ...]]]:
    foe = fighter(Skill.SLEEP, Skill.PARALYSE, Skill.SEAL_SPELLS, Skill.BLIND, Skill.POISON, tier=0)
    for wisdom in WITS:
        own = fighter(
            Skill.SPELL, Skill.HEAL, Skill.MIRROR, Skill.PSYCHE_UP, wisdom=wisdom, tier=0, mp=40
        )
        tired = fighter(wisdom=wisdom, mp=0, hp=30, level=5)
        metal = fighter(traits=Trait.METAL_BODY, hp=20)
        trio = own, fighter(hp=40), fighter()
        yield versus(trio, (foe, foe, fighter(hp=30, defense=1))), ()
        yield versus((own,), (metal,)), (once(on_self(0, Skill.PSYCHE_UP)),)
        yield versus((tired,), (foe, foe, foe)), ()
        yield versus(trio, (foe, foe)), (
            afflict(4, Skill.SEAL_SPELLS, 0, "SpellSeal"), afflict(4, Skill.BLIND, 0, "Blindness"),
        )
        yield versus(trio, (foe, foe)), (afflict(0, Skill.MIRROR, 0, "SpellMirror"),)
        yield versus((own, fighter(), fighter()), (fighter(Skill.SHARED_WOUND),)), (
            once(cast(4, Skill.SHARED_WOUND, 1)),
        )


def skill_scores(match: Match) -> Iterator[Case]:
    tables = _answerable(match)
    active = [id for id in range(256) if not match.catalog.skill(id).is_idle]
    for battle, setup in _situations():
        questions = tuple((0, tactic, 0, id) for id in active for tactic in TACTICS)
        yield Case(battle, setup=setup, tables=tables, questions=questions)


def wild_scores(match: Match) -> Iterator[Case]:
    tables = _answerable(match)
    active = [id for id in range(256) if not match.catalog.skill(id).is_idle]
    for hurt in (900, 60):
        pair = (fighter(hp=hurt), fighter()), (fighter(hp=hurt, mp=9), fighter(mp=400))
        questions: tuple[Question, ...] = tuple(
            (4, tactic, instinct, id) for id in active for tactic in TACTICS
            for instinct in INSTINCTS
        )
        yield Case(versus(*pair, Mode.SOLO), tables=tables, questions=questions)


def wit_bounds(match: Match) -> Iterator[Case]:
    tables = _answerable(match)
    active = [id for id in range(256) if not match.catalog.skill(id).is_idle]
    wits = [match.stage.wit_of(wisdom) for wisdom in range(MAX_WISDOM + 1)]
    for wisdom in range(MAX_WISDOM):
        if wits[wisdom] == wits[wisdom + 1]:
            continue
        for edge in (wisdom, wisdom + 1):
            own = fighter(Skill.SPELL, Skill.HEAL, wisdom=edge, tier=0, mp=40)
            foes = fighter(Skill.SLEEP, tier=0), fighter(hp=30, defense=1)
            yield Case(
                versus((own, fighter(hp=40)), foes), tables=tables,
                questions=tuple((0, tactic, 0, id) for id in active for tactic in BOLD_TACTICS),
            )


RULES = (
    Rule("skill_scores", skill_scores, (), meters_conditions=True),
    Rule("wild_scores", wild_scores, ()),
    Rule("wit_bounds", wit_bounds, ()),
)
