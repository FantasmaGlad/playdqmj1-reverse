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
    level,
    lost_hp,
    on_self,
    once,
    turns_left,
    versus,
)
from harness.battle.rules.script import Case, Rule

BLOWS = (
    Skill.ATTACK, Skill.SPELL, Skill.SIDE_SPELL, Skill.BREATH, Skill.FLAME_STRIKE, Skill.WIND,
    Skill.SLEEP, Skill.LOWER_ATTACK, Skill.DEATH, Skill.SWEEP, Skill.HEAL, Skill.STEAL_MP,
)
STANCES = (
    Skill.COUNTER, Skill.BRACE, Skill.BULWARK, Skill.SHROUD, Skill.WARD, Skill.INTERCEPT,
    Skill.MIRROR, Skill.DEFEND,
)


def _side_hurt(seen) -> Iterator[str]:
    seen = seen[:2]
    struck = [slot for slot in (4, 5, 6) if f"{slot}.hp" in seen[-1]]
    yield "striker hurt" if lost_hp(seen, 0) > 0 else "striker safe"
    yield "target hurt" if any(lost_hp(seen, slot) > 0 for slot in struck) else "target safe"


def reflection(_match: Match) -> Iterator[Case]:
    for skill in BLOWS:
        target = 0 if skill == Skill.HEAL else 4
        for own_tier in (1, 3, 5, 6, 7):
            foes = tuple(fighter(tier=tier) for tier in (6, 7, 1))
            yield Case(
                versus((fighter(skill, tier=own_tier),), foes), ((cast(0, skill, target),),), 10,
                (), _side_hurt,
            )
        mirrored = afflict(4, Skill.MIRROR, 4, "SpellMirror")
        foes = (fighter(Skill.MIRROR), fighter())
        yield Case(
            versus((fighter(skill, tier=0),), foes), ((cast(0, skill, target),),), 24,
            (mirrored,), _side_hurt,
        )


def protections(_match: Match) -> Iterator[Case]:
    for skill, name in (
        (Skill.MIRROR, "SpellMirror"), (Skill.BARRIER, "BreathBarrier"),
        (Skill.SIDE_BARRIER, "BreathBarrier"), (Skill.FORTIFY, "FortifiedResistance"),
        (Skill.DODGE, "Dodge"), (Skill.REGENERATE, "Regeneration"),
        (Skill.CRITICAL_WARD, "CriticalWard"),
    ):
        holder = 4 if skill == Skill.CRITICAL_WARD else 0

        def held(seen, name=name, holder=holder) -> Iterator[str]:
            yield f"{name} {turns_left(seen[1], holder, name)}"
            yield "expired" if not level(seen[-1], holder, name) else "kept"

        yield Case(
            versus((fighter(skill),), (fighter(),)),
            ((cast(0, skill, holder),), *((defend(holder),),) * 8), 10, (), held,
        )
    for first, second, target in (
        (Skill.WEAKEN, Skill.FORTIFY, 4), (Skill.FORTIFY, Skill.WEAKEN, 4),
        (Skill.WEAKEN_MORE, Skill.WEAKEN, 4),
    ):
        caster = {Skill.FORTIFY: 4}
        yield Case(
            versus((fighter(Skill.WEAKEN, Skill.WEAKEN_MORE),),
                   (fighter(Skill.FORTIFY, tier=0),) * 3),
            ((cast(caster.get(second, 0), second, target),),), 20,
            (once(cast(caster.get(first, 0), first, target)),),
        )


def stances(_match: Match) -> Iterator[Case]:
    for stance in STANCES:
        for skill in BLOWS:
            target = 0 if skill == Skill.HEAL else 4
            foes = fighter(stance, tier=0), fighter(tier=0), fighter()
            own = fighter(skill, tier=0), fighter(Skill.SPELL)
            turn = (
                on_self(4, stance), cast(0, skill, target), cast(1, Skill.SPELL, 4),
            )
            yield Case(versus(own, foes), (turn, (attack(1, 4),)), 6, (), _side_hurt)


def side_effects(_match: Match) -> Iterator[Case]:
    for guard in (Skill.HEADWIND, Skill.INTERCEPT, Skill.DISPEL_ALL):
        for breaths in range(3):
            own = (fighter(Skill.ICE_BREATH, Skill.SPELL),) * 3
            foes = (fighter(guard),) * 3
            blown = (cast(slot, Skill.ICE_BREATH, 4) for slot in range(breaths))
            first = (cast(4, guard, 4), *blown)
            later = (cast(2, Skill.ICE_BREATH, 4), cast(1, Skill.SPELL, 4))
            yield Case(versus(own, foes), (first, later, later), 6, (), _side_hurt)
    yield Case(
        versus((fighter(Skill.ICE_BREATH, attack=999),) * 2,
               (fighter(Skill.INTERCEPT, hp=60, defense=1), fighter(hp=60), fighter())),
        ((on_self(4, Skill.INTERCEPT), attack(0, 4), cast(1, Skill.ICE_BREATH, 5)),), 20,
        (), _side_hurt,
    )


def dispels(_match: Match) -> Iterator[Case]:
    boons = (
        Skill.RAISE_ATTACK, Skill.RAISE_DEFENSE, Skill.BARRIER, Skill.FORTIFY, Skill.MIRROR,
        Skill.REGENERATE, Skill.PSYCHE_UP, Skill.DODGE,
    )
    banes = (
        Skill.LOWER_ATTACK, Skill.LOWER_DEFENSE, Skill.POISON, Skill.ENVENOM, Skill.CONFUSE,
        Skill.BLIND, Skill.SEAL_SPELLS, Skill.SEAL_DANCES, Skill.SEAL_BREATHS, Skill.WEAKEN,
        Skill.CRITICAL_WARD, Skill.PARALYSE, Skill.SLEEP,
    )
    for dispel in (Skill.CLEANSE, Skill.DISPEL, Skill.DISPEL_ALL):
        for given in (*boons, *banes):
            foes = (fighter(dispel, given, tier=0),) * 2
            own = fighter(dispel, given, tier=0),
            caster = 4 if given in boons else 0
            by_foe = dispel == Skill.CLEANSE
            yield Case(
                versus(own, foes), ((cast(5 if by_foe else 0, dispel, 4),), (attack(0, 4),)), 4,
                (once(cast(caster, given, 4)), once(cast(caster, given, 4))),
                lambda seen: ["shown"] if seen[0] != seen[1] else [],
            )


def ripostes(_match: Match) -> Iterator[Case]:
    for weapon in (0, 119, 124, 125):
        for skill in (Skill.ATTACK, Skill.FLAME_STRIKE, Skill.SPELL, Skill.SWEEP):
            striker = fighter(skill, Skill.SHARED_WOUND, weapon=weapon)
            wary = fighter(traits=Trait.RIPOSTE, tier=0)
            yield Case(
                versus((striker,), (wary, wary)), ((cast(0, skill, 4),),), 24,
                (once(cast(0, Skill.SHARED_WOUND, 4)),), _side_hurt,
            )


RULES = (
    Rule("reflection", reflection, ("striker hurt", "target safe")),
    Rule("protections", protections, ("expired", "SpellMirror 2", "FortifiedResistance 4")),
    Rule("stances", stances, ("striker hurt", "striker safe", "target hurt", "target safe")),
    Rule("side_effects", side_effects, ("striker hurt", "striker safe")),
    Rule("dispels", dispels, ("shown",)),
    Rule("ripostes", ripostes, ("striker hurt", "striker safe")),
)
