from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import NamedTuple

from harness import known, primitives
from harness.battle import campaign, formulas, scenes, scouting
from harness.battle.match import STRAYS
from harness.battle.minds import REQUIRED_CONDITIONS
from harness.battle.rules import DUE_TURNS, RULES
from harness.battle.rules.script import perform
from harness.battle.vectors import play_vectors
from harness.errors import Unavailable
from harness.gaps import Gap
from harness.report import Outcome, pairs
from harness.roster import cases
from harness.workshop import Workshop

BATTLES_PER_SHARD = 25
VECTORS_PER_SHARD = 500
SKILL, KNOWN = "skill", "known"
FORMULA_KINDS = {SKILL: formulas.SKILL_VECTORS, KNOWN: len(formulas.ACTIONS)}
OWNERS = {
    "gift": "gifts", "story": "gifts", "scouted": "scouted", "leftover": "leftovers",
    "lineage": "bred", "forged": "bred", "range": "bred", "species": cases.TABLES,
    "group": cases.TABLES,
}

Narrate = Callable[[str], None]


class Shard(NamedTuple):
    bench: str
    part: str
    numbers: range
    only: str | None = None


@dataclass(frozen=True)
class Bench:
    name: str
    summary: str
    shards: Callable[[], Iterator[Shard]]
    locate: Callable[[str], Iterator[Shard]]
    play: Callable[[Workshop, Shard, Narrate], Outcome]
    headline: Callable[[Counter[str]], str]
    units: tuple[str, ...]
    due: Mapping[str, int] = field(default_factory=dict)
    gap: Gap | None = None
    least: Mapping[str, int] = field(default_factory=dict)

    def compares(self, counts: Counter[str]) -> bool:
        return any(counts[unit] for unit in self.units)

    def lost(self, counts: Counter[str]) -> list[str]:
        return [
            f"{name}: {due} due, {counts[name]} played"
            for name, due in self.due.items() if counts[name] != due
        ] + [
            f"{name}: at least {least} due, {counts[name]} played"
            for name, least in self.least.items() if counts[name] < least
        ]


def _plain(*names: str) -> Callable[[Counter[str]], str]:
    return lambda counts: pairs((name, counts[name]) for name in names)


def _spread(bench: str, part: str, count: int, size: int) -> Iterator[Shard]:
    for start in range(0, count, size):
        yield Shard(bench, part, range(start, min(start + size, count)))


def _numbered(bench: str, limits: dict[str, int]) -> Callable[[str], Iterator[Shard]]:
    def locate(case: str) -> Iterator[Shard]:
        if case in limits:
            yield from _spread(bench, case, limits[case], VECTORS_PER_SHARD)
            return
        kind, _, number = case.partition(":")
        if kind not in limits or not number.isdecimal() or int(number) >= limits[kind]:
            raise Unavailable(f"{bench} has no case {case}")
        yield Shard(bench, kind, range(int(number), int(number) + 1), case)
    return locate


def _locate_battle(case: str) -> Iterator[Shard]:
    if not case.isdecimal() or int(case) >= campaign.BATTLES:
        raise Unavailable(f"battles has no case {case}")
    yield Shard("battles", "", range(int(case), int(case) + 1), case)


def _locate_rule(case: str) -> Iterator[Shard]:
    name, _, turn = case.partition(":")
    if name not in RULES or not (turn.isdecimal() or case == name):
        raise Unavailable(f"rules has no case {case}")
    yield Shard("rules", name, range(0), turn or None)


def _locate_scene(case: str) -> Iterator[Shard]:
    yield Shard("scenes", "", range(0), case)


def _locate_member(case: str) -> Iterator[Shard]:
    source = OWNERS.get(case.split("-")[0])
    if source is None:
        raise Unavailable(f"roster has no case {case}")
    if source == cases.TABLES:
        yield Shard("roster", source, range(0), case)
        return
    for part in range(cases.SOURCES[source]):
        yield Shard("roster", source, range(part, part + 1), case)


def _play_primitives(shop: Workshop, shard: Shard, _narrate: Narrate) -> Outcome:
    return primitives.play_primitives(shop.primitives, shard.part, shard.numbers)


def _play_formulas(shop: Workshop, shard: Shard, narrate: Narrate) -> Outcome:
    if shard.part == KNOWN:
        return formulas.play_known_actions(shop.match, shard.numbers)
    return play_vectors(shop.match, SKILL, formulas.play_skill_vector, shard.numbers, narrate)


def _play_scouting(shop: Workshop, shard: Shard, narrate: Narrate) -> Outcome:
    return scouting.play_situation(shop.match, shard.part, shard.numbers, narrate)


def _play_rule(shop: Workshop, shard: Shard, narrate: Narrate) -> Outcome:
    only = int(shard.only) if shard.only else None
    return perform(shop.match, RULES[shard.part], only, narrate)


def _play_scenes(shop: Workshop, shard: Shard, narrate: Narrate) -> Outcome:
    return scenes.play_scenes(
        shop.scene_match, shop.scenes, shop.materials.recorded_battles, shard.only, narrate
    )


def _play_battles(shop: Workshop, shard: Shard, narrate: Narrate) -> Outcome:
    return campaign.play_battles(shop.answerable_match, shard.numbers, narrate)


def _play_roster(shop: Workshop, shard: Shard, narrate: Narrate) -> Outcome:
    if shard.part == cases.TABLES:
        return cases.play_tables(shop.roster, shard.only)
    return cases.play_roster(shop.roster, shard.part, shard.numbers.start, shard.only, narrate)


def _battles_headline(counts: Counter[str]) -> str:
    skills = {name for name in counts if name.startswith("skill ")}
    conditions = [name for name in counts if name.startswith("condition ") and counts[name]]
    routines = {name for name in counts if name.startswith("routine ")}
    logs = [int(name.split()[1]) for name in counts if name.startswith("log ")]
    names = (
        "battles", "turns", "orders", "items", "actions", "choices", "scores", "aims",
        "weighed", STRAYS, "endless",
    )
    return pairs((
        *((name, counts[name]) for name in names), ("skills", len(skills)),
        ("conditions", len(conditions)), ("routines", len(routines)),
        ("longest_log", max(logs, default=0)),
    ))


PRIMITIVES = Bench(
    "primitives",
    "The four random generators and the checksum and validation of a save slot.",
    lambda: (
        Shard("primitives", kind, range(count)) for kind, count in primitives.KINDS.items()
    ),
    _numbered("primitives", primitives.KINDS), _play_primitives, _plain("draws", "save_slots"),
    ("draws", "save_slots"),
    {"draws": primitives.DUE_DRAWS, "save_slots": primitives.SLOTS},
)
FORMULAS = Bench(
    "formulas",
    "One action by random fighters in every battle mode, and the list of those the core plays.",
    lambda: (
        shard for kind, count in FORMULA_KINDS.items()
        for shard in _spread("formulas", kind, count, VECTORS_PER_SHARD)
    ),
    _numbered("formulas", FORMULA_KINDS), _play_formulas,
    _plain("vectors", "actions", "known"), ("vectors", "known"),
    {
        "vectors": formulas.SKILL_VECTORS, "actions": formulas.DUE_ACTIONS,
        "known": len(formulas.ACTIONS),
    },
)
SCOUTING = Bench(
    "scouting",
    "Whole scouting attempts, then the share of a strike and the final roll on their own.",
    lambda: (
        shard for kind, count in scouting.KINDS.items()
        for shard in _spread("scouting", kind, count, VECTORS_PER_SHARD)
    ),
    _numbered("scouting", scouting.KINDS),
    _play_scouting, _plain("vectors"), ("vectors",),
    {"vectors": sum(scouting.KINDS.values())},
    known.SCOUTING,
)
RULE_BOOK = Bench(
    "rules",
    "Directed turns for each battle rule, which must show every outcome the rule allows.",
    lambda: (Shard("rules", name, range(0)) for name in RULES),
    _locate_rule, _play_rule, _plain("rules", "turns"), ("turns",),
    {"rules": len(RULES), "turns": DUE_TURNS},
)
SCENES = Bench(
    "scenes",
    "The scenes of the core on its synthetic tables, and the record the core tests replay.",
    lambda: iter((Shard("scenes", "", range(0)),)),
    _locate_scene, _play_scenes, _plain("scenes", "turns", "actions"),
    ("turns",),
    least={"scenes": scenes.LEAST_SCENES, "turns": scenes.LEAST_TURNS},
)
BATTLES = Bench(
    "battles",
    "Whole random battles with skills, items and the choices of the artificial players.",
    lambda: _spread("battles", "", campaign.BATTLES, BATTLES_PER_SHARD),
    _locate_battle, _play_battles, _battles_headline, ("turns", "choices", "scores"),
    campaign.DUE,
    known.BATTLES,
    {
        **{f"routine {id}": 1 for id in campaign.AIMING_ROUTINES},
        **{f"condition {id}": 1 for id in REQUIRED_CONDITIONS},
    },
)
ROSTER = Bench(
    "roster",
    "Monsters built by the game that a team may field, forged ones it may not, and the tables "
    "that bound them.",
    lambda: iter((Shard("roster", cases.TABLES, range(0)), *(
        Shard("roster", source, range(part, part + 1))
        for source, parts in cases.SOURCES.items() for part in range(parts)
    ))),
    _locate_member, _play_roster,
    _plain(*cases.DUE), ("accepted", "refused", "ranges", "species", "groups"), cases.DUE,
)
BENCHES = {
    bench.name: bench for bench in (
        PRIMITIVES, FORMULAS, SCOUTING, RULE_BOOK, SCENES, BATTLES, ROSTER,
    )
}
