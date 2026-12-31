from __future__ import annotations

import random
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from bench.source import Fault

MOST_EACH = 120
SAME, NOT_C, OPEN = "same code", "does not compile", "open"
ALIKE, BEYOND = "alike", "not drawn"


@dataclass(frozen=True)
class Planted:
    name: str
    rank: int
    fault: Fault
    more: tuple[Fault, ...] = ()

    @property
    def faults(self) -> tuple[Fault, ...]:
        return self.fault, *self.more


@dataclass
class Chosen:
    places: int = 0
    planted: list[Planted] = field(default_factory=list)
    spared: Counter[str] = field(default_factory=Counter)
    crashed: list[tuple[Planted, str]] = field(default_factory=list)
    unplanted: int = 0

    def shown(self) -> dict[str, int]:
        return {"places": self.places, "planted": len(self.planted), **{name: self.spared[name] for name in (SAME, ALIKE, BEYOND, NOT_C)}}


def chosen_from(faults: Sequence[Planted], sorted_out: Mapping[int, str], causes: Mapping[int, str], after: int, rng: random.Random) -> Chosen:
    found, met = Chosen(len(faults)), set()
    for each in sorted(faults, key=lambda each: not each.fault.is_width):
        kind, _, mark = sorted_out.get(each.rank, "").partition(" ")
        if kind == OPEN and mark not in met:
            met.add(mark)
            found.planted.append(Planted(each.name, each.rank + after, each.fault))
        elif kind == OPEN:
            found.spared[ALIKE] += 1
        elif each.rank in sorted_out:
            found.spared[SAME if sorted_out[each.rank] == SAME else NOT_C] += 1
        else:
            found.crashed.append((each, causes[each.rank]))
    if len(found.planted) > MOST_EACH:
        widths, others = ([each for each in found.planted if each.fault.is_width is kind] for kind in (True, False))
        kept = widths[:MOST_EACH]
        found.unplanted, found.spared[BEYOND] = len(widths) - len(kept), len(found.planted) - MOST_EACH
        found.planted = sorted([*kept, *rng.sample(others, min(len(others), MOST_EACH - len(kept)))], key=lambda each: each.rank)
    return found
