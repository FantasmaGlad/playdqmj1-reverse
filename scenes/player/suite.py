from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path

from player.scene import load

MOST_SHARES = 16
SHARE = re.compile(r"([1-9]\d?)/([1-9]\d?)")


def share(text: str) -> tuple[int, int]:
    found = SHARE.fullmatch(text)
    if not found or not int(found[1]) <= int(found[2]) <= MOST_SHARES:
        raise ValueError(text)
    return int(found[1]), int(found[2])


def shared(scenes: Sequence[Path], which: int, count: int) -> list[Path]:
    weights = {path: load(path).frames for path in scenes}
    loads, chosen = [0] * count, [[] for _ in range(count)]
    for path in sorted(weights, key=lambda one: (-weights[one], one)):
        lightest = loads.index(min(loads))
        loads[lightest] += weights[path]
        chosen[lightest].append(path)
    return chosen[which - 1]
