from __future__ import annotations

from collections.abc import Iterator

from harness.battle.match import Match
from harness.battle.model import Mode
from harness.battle.rules.cast import (
    Skill,
    afflict,
    cast,
    defend,
    fighter,
    holds,
    level,
    lost_hp,
    once,
    turns_left,
    versus,
)
from harness.battle.rules.script import Case, Rule, Until
from harness.battle.snapshot import Snapshot

SKILL_SIZE = 40
PRIMARY_CATEGORY, SECONDARY_CATEGORY = 0x17, 0x18
CATEGORIES = range(13)
CHANCE_CATEGORIES = frozenset((1, 2, 3, 4, 9, 10, 11, 12))
CHANCE_SEEDS = 450
TIER_TRIPLES = ((0, 1, 2), (3, 4, 5), (6, 7, 0))
SHIFTS = ((), (Skill.FORTIFY,), (Skill.WEAKEN,), (Skill.WEAKEN_MORE,))


def _with_category(match: Match, skill: int, category: int) -> dict[str, bytes]:
    table = bytearray(match.tables["TokugiDataTbl.bin"])
    record = skill * SKILL_SIZE
    table[record + PRIMARY_CATEGORY] = table[record + SECONDARY_CATEGORY] = category
    return {"TokugiDataTbl.bin": bytes(table)}


def status_success(match: Match) -> Iterator[Case]:
    for category in CATEGORIES:
        tables = _with_category(match, Skill.BLIND, category)
        for shift in SHIFTS:
            for triple in TIER_TRIPLES:
                own = fighter(Skill.BLIND, Skill.WEAKEN, Skill.WEAKEN_MORE)
                foes = tuple(fighter(Skill.FORTIFY, tier=tier) for tier in triple)
                caster = 4 if shift == (Skill.FORTIFY,) else 0
                setup = tuple(once(cast(caster, skill, 4)) for skill in shift)
                fine = category in CHANCE_CATEGORIES and not shift and 6 not in triple
                yield Case(
                    versus((own,), foes), ((cast(0, Skill.BLIND, 4),),),
                    CHANCE_SEEDS if fine else 12, setup, _landed_or_not("Blindness"), tables,
                )


def _landed_or_not(name: str):
    return lambda seen: (
        "landed" if level(seen[-1], slot, name) else "failed" for slot in (4, 5, 6)
        if f"{slot}.alive" in seen[-1]
    )


def ailment_turns(_match: Match) -> Iterator[Case]:
    kinds = (
        (Skill.SLEEP, "Sleep"), (Skill.PARALYSE, "Paralysis"), (Skill.CONFUSE, "Confusion"),
        (Skill.BLIND, "Blindness"), (Skill.SEAL_SPELLS, "SpellSeal"),
    )
    for mode in (Mode.SOLO, Mode.ARENA):
        for skill, name in kinds:
            for actor, target in ((0, 4), (4, 0)):
                pair = (fighter(skill, tier=0),), (fighter(skill, tier=0),)

                def lasting(seen: list[Snapshot], name=name, target=target) -> Iterator[str]:
                    if level(seen[-1], target, name):
                        yield f"{name} {turns_left(seen[-1], target, name)}"

                yield Case(versus(*pair, mode), ((cast(actor, skill, target),),), 60, (), lasting)


def lost_actions(_match: Match) -> Iterator[Case]:
    for skill, name in (
        (Skill.SLEEP, "Sleep"), (Skill.PARALYSE, "Paralysis"), (Skill.PIN, "Pinned"),
        (Skill.STUN, "Stun"),
    ):
        sleeper = fighter(Skill.SPELL, tier=0)
        waiting = (cast(4, Skill.SPELL, 0), defend(0))
        yield Case(
            versus((fighter(skill),), (sleeper,)), (waiting,) * 6, 4,
            (afflict(0, skill, 4, name),),
            lambda seen, name=name: (
                [f"{name} lost"] if level(seen[1], 4, "mp") == level(seen[0], 4, "mp") else []
            ) + ([f"{name} freed"] if level(seen[-1], 4, "mp") < level(seen[0], 4, "mp") else []),
        )


def gate_order(_match: Match) -> Iterator[Case]:
    skills = (Skill.PARALYSE, Skill.SLEEP, Skill.CONFUSE, Skill.PIN, Skill.STUN)
    names = ("Paralysis", "Sleep", "Confusion", "Pinned", "Stun")
    for first in range(len(skills)):
        for second in range(len(skills)):
            if first == second:
                continue
            pair = tuple(cast(actor, skills[second], 4) for actor in (0, 1))
            yield Case(
                versus((fighter(*skills),) * 2, (fighter(Skill.SPELL, tier=0),)),
                (pair, *((cast(4, Skill.SPELL, 0),),) * 3), 8,
                (afflict(0, skills[first], 4, names[first]),),
                lambda seen: ["two ailments"] if sum(
                    level(seen[1], 4, name) != 0 for name in names
                ) > 1 else [],
            )


def confusion(_match: Match) -> Iterator[Case]:
    trio = (fighter(Skill.SPELL, Skill.CONFUSE, tier=0),) * 3

    def victim(seen: list[Snapshot]) -> Iterator[str]:
        hurt = [slot for slot in (0, 1, 2, 4, 5, 6) if lost_hp(seen, slot) > 0]
        yield "idle" if not hurt else "own side" if hurt[0] >= 4 else "foe"
        if 4 in hurt and not level(seen[-1], 4, "Confusion"):
            yield "freed by its own blow"

    yield Case(
        versus(trio, trio), ((cast(4, Skill.SPELL, 0),),), 400,
        (afflict(0, Skill.CONFUSE, 4, "Confusion"),), victim,
    )
    yield Case(
        versus(trio, trio), ((cast(4, Skill.SPELL, 0),),) * 8, 20,
        (afflict(0, Skill.CONFUSE, 4, "Confusion"),),
    )


def waking(_match: Match) -> Iterator[Case]:
    for mode in (Mode.ARENA, Mode.SOLO, Mode.WIFI_SYNCED):
        for actor, target in ((0, 4), (4, 0)):
            for skill, name in ((Skill.SLEEP, "Sleep"), (Skill.CONFUSE, "Confusion")):
                for blow in (Skill.ATTACK, Skill.SPELL, Skill.FLAME_STRIKE):
                    pair = (fighter(skill, blow, tier=0),), (fighter(skill, blow, tier=0),)

                    def woken(seen: list[Snapshot], target=target, name=name) -> Iterator[str]:
                        yield "kept" if level(seen[-1], target, name) else "woken"

                    yield Case(
                        versus(*pair, mode), ((cast(actor, blow, target),),), 40,
                        (afflict(actor, skill, target, name),), woken,
                    )


def poison(_match: Match) -> Iterator[Case]:
    for skill in (Skill.POISON, Skill.ENVENOM):
        for hp in (5, 40, 400, 999):
            for other, name in ((None, ""), (Skill.PARALYSE, "Paralysis"), (Skill.SLEEP, "Sleep")):
                sick = fighter(tier=0, hp=hp)
                setup = (afflict(0, skill, 4, "Poison"),)
                if other:
                    both = holds((4, "Poison"), (4, name))
                    setup += (Until((cast(0, other, 4),), both),)
                yield Case(
                    versus((fighter(skill, Skill.PARALYSE, Skill.SLEEP),), (sick, fighter())),
                    ((defend(4),),) * 18, 1, setup,
                    lambda seen: ["dead of poison"] if seen[-1]["4.alive"] == "0" else ["hurt"],
                )


def blindness(_match: Match) -> Iterator[Case]:
    own, foe = fighter(Skill.FLAME_STRIKE, Skill.SPELL, tier=0), fighter(Skill.BLIND)
    for skill in (Skill.ATTACK, Skill.FLAME_STRIKE, Skill.SPELL):
        yield Case(
            versus((own,), (foe,)), ((cast(0, skill, 4),),), 120,
            (afflict(4, Skill.BLIND, 0, "Blindness"),),
            lambda seen: ["hit"] if lost_hp(seen, 4) else ["missed"],
        )


def ailment_skills(match: Match) -> Iterator[Case]:
    formulas = {57, 58, 59, 61, 62, 64, 65, 79, 147, 148, 149, 150, 151, 153, *range(155, 158),
                *range(163, 167)}
    skills = [id for id in range(256) if match.catalog.skill(id).formula in formulas]
    for skill in skills:
        for triple in TIER_TRIPLES:
            foes = tuple(fighter(tier=tier) for tier in triple)
            yield Case(
                versus((fighter(skill),), foes),
                ((cast(0, skill, 4),), (cast(4, Skill.ATTACK, 0),)), 12, (), _changed(4),
            )
        for actor, target in ((0, 4), (4, 0)):
            pair = (fighter(skill, tier=0),), (fighter(skill, tier=0),)
            yield Case(
                versus(*pair, Mode.SOLO), ((cast(actor, skill, target),),), 20, (),
                _changed(target),
            )


AILMENTS = (
    "Poison", "Sleep", "Paralysis", "Confusion", "Blindness", "SpellSeal", "DanceSeal",
    "BreathSeal", "WeakenedResistance", "Stun", "Pinned",
)


def _changed(slot: int):
    return lambda seen: (name for name in AILMENTS if level(seen[1], slot, name))


def ailment_stacking(_match: Match) -> Iterator[Case]:
    kinds = {
        "Sleep": Skill.SLEEP, "Paralysis": Skill.PARALYSE, "Confusion": Skill.CONFUSE,
        "Poison": Skill.POISON, "Blindness": Skill.BLIND, "SpellSeal": Skill.SEAL_SPELLS,
        "DanceSeal": Skill.SEAL_DANCES, "BreathSeal": Skill.SEAL_BREATHS,
    }
    for held, first in kinds.items():
        for second in (*kinds.values(), Skill.ENVENOM):
            own = fighter(first, second)
            yield Case(
                versus((own,), (fighter(tier=0),)), ((cast(0, second, 4),),), 8,
                (afflict(0, first, 4, held),),
                lambda seen, held=held: ["replaced" if not level(seen[-1], 4, held) else "kept"],
            )


RULES = (
    Rule("status_success", status_success, ("landed", "failed")),
    Rule("ailment_turns", ailment_turns, (
        "Sleep 1", "Sleep 4", "Paralysis 1", "Paralysis 4", "Confusion 4", "SpellSeal 3",
        "SpellSeal 6",
    )),
    Rule("lost_actions", lost_actions, tuple(
        f"{name} {state}" for name in ("Sleep", "Paralysis", "Pinned", "Stun")
        for state in ("lost", "freed")
    )),
    Rule("gate_order", gate_order, ("two ailments",)),
    Rule("confusion", confusion, ("idle", "own side", "foe", "freed by its own blow")),
    Rule("waking", waking, ("woken", "kept")),
    Rule("poison", poison, ("dead of poison", "hurt")),
    Rule("blindness", blindness, ("hit", "missed")),
    Rule("ailment_skills", ailment_skills, AILMENTS),
    Rule("ailment_stacking", ailment_stacking, ("replaced", "kept")),
)
