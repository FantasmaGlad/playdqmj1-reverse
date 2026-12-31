from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator

type Late = dict[tuple[int, int], Counter[int]]


def _by_byte(late: dict[tuple[int, int], Counter[int]]) -> dict[int, Counter[int]]:
    found: dict[int, Counter[int]] = {}
    for (address, size), turns in late.items():
        for at in range(address, address + size):
            found[at] = found[at] + turns if at in found else turns
    return found


def read_after_calls(original: Late, mine: Late, is_cell: Callable[[int], bool]) -> Iterator[tuple[tuple[int, int], int, bool]]:
    theirs, ours = _by_byte(original), _by_byte(mine)
    nothing: Counter[int] = Counter()
    for address, size in {**original, **mine}:
        if not is_cell(address):
            continue
        pairs = [(theirs.get(at, nothing), ours.get(at, nothing)) for at in range(address, address + size)]
        last = max(max(turns, default=0) for pair in pairs for turns in pair)
        apart = max((turn for first, second in pairs if first != second for turn in first.keys() | second.keys() if first[turn] != second[turn]), default=0)
        for call in range(last):
            yield (address, size), call, call < apart
