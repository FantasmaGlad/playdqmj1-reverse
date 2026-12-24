from __future__ import annotations

from batching.cut import PILOT, Batch, Cut
from batching.gamemap import MODULES

FIRST_MODULE = "overlay1"
BATTLE, CALLS = "battle", "calls"
ORDERS = (BATTLE, CALLS)


def _needed_first(cut: Cut) -> set[str]:
    called = {target for place, targets in cut.scope.calls.items() if place[0] == FIRST_MODULE for target in targets}
    return {
        batch.name
        for batch in cut.batches
        if any(place[0] == FIRST_MODULE or place[0] == "arm9" and place in called for place in batch.places)
    }


def ordered(cut: Cut, order: str) -> list[Batch]:
    first = _needed_first(cut) if order == BATTLE else set()

    def key(batch: Batch) -> tuple:
        start = batch.functions[0]
        return (
            batch.name != PILOT,
            batch.name not in first,
            batch.top,
            round(batch.level, 1),
            -batch.callers,
            MODULES.index(start.module),
            start.address,
        )

    return sorted(cut.batches, key=key)


def late_models(cut: Cut, ranked: list[Batch]) -> dict[str, list[str]]:
    rank = {place: number for number, batch in enumerate(ranked) for place in batch.places}
    found: dict[str, list[str]] = {}
    for number, batch in enumerate(ranked):
        late = {rank[cut.models[place]] for place in batch.places if place in cut.models} - set(range(number + 1))
        found[batch.name] = [ranked[each].name for each in sorted(late)]
    return found
