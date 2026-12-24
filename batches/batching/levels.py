from __future__ import annotations

from collections.abc import Mapping, Sequence


def _follow[Node](start: Node, calls: Mapping[Node, Sequence[Node]], ranks: dict[Node, int], levels: dict[Node, int]) -> None:
    path = [(start, iter(calls[start]))]
    ranks[start] = len(ranks)
    lows, waiting = {start: ranks[start]}, [start]
    while path:
        node, left = path[-1]
        for target in left:
            if target not in ranks:
                ranks[target] = lows[target] = len(ranks)
                waiting.append(target)
                path.append((target, iter(calls[target])))
                break
            if target not in levels:
                lows[node] = min(lows[node], ranks[target])
        else:
            path.pop()
            if path:
                lows[path[-1][0]] = min(lows[path[-1][0]], lows[node])
            if lows[node] == ranks[node]:
                cycle = waiting[waiting.index(node) :]
                del waiting[-len(cycle) :]
                below = [levels[target] + 1 for each in cycle for target in calls[each] if target in levels]
                levels.update(dict.fromkeys(cycle, max(below, default=0)))


def levels_of[Node](calls: Mapping[Node, Sequence[Node]]) -> dict[Node, int]:
    ranks: dict[Node, int] = {}
    levels: dict[Node, int] = {}
    for node in calls:
        if node not in ranks:
            _follow(node, calls, ranks, levels)
    return levels
