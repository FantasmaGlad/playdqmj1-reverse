from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from typing import NamedTuple

from harness.report import Divergence


class Gap(NamedTuple):
    reason: str
    cases: Mapping[str, int]

    def changes(self, divergences: Iterable[Divergence]) -> Iterator[str]:
        found = tally(divergences)
        for name in sorted(self.cases.keys() | found.keys()):
            known = self.cases.get(name, 0)
            if found[name] != known:
                yield f"{name}: {known} cases known to diverge, {found[name]} do"


def tally(divergences: Iterable[Divergence]) -> Counter[str]:
    return Counter(
        f"{one.case.partition(':')[0]} {difference.name}"
        for one in divergences for difference in one.differences
    )


SCOUTING = Gap(
    "The core does not play the whole strike of a scouting attempt (0x021A81AC): the game draws "
    "more often and counts the weapon.",
    {
        "armed chance": 261, "armed solo": 285, "armed succeeded": 8,
        "critical chance": 109, "critical solo": 118, "critical succeeded": 2,
        "dodged chance": 110, "dodged solo": 89, "dodged succeeded": 1,
        "group_weapon solo": 120, "group_weapon succeeded": 2,
        "metal_body chance": 120, "metal_body solo": 118, "metal_body succeeded": 1,
        "ordinary chance": 108, "ordinary solo": 118, "ordinary succeeded": 2,
        "party chance": 117, "party solo": 120, "party succeeded": 12,
        "random chance": 420, "random solo": 926, "random succeeded": 52, "random synced": 1287,
        "wounded chance": 108, "wounded solo": 118, "wounded succeeded": 2,
    },
)
LAST_FALL = Gap(
    "When both sides fall together in solo, the game gives the defeat to the player (0x021AC5DC) "
    "and the core a draw.",
    {"last_fall winner": 2},
)
