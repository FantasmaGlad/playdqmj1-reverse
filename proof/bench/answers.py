from __future__ import annotations

import re
from collections.abc import Mapping

WEIGHED = re.compile(r"(.*)\|(\d{1,18})\|(\d{1,18})", re.DOTALL)


def weighed(told: str, cases: int, work: int) -> str:
    return f"{told}|{cases}|{work}"


def parted(answer: str) -> tuple[str, int, int]:
    found = WEIGHED.fullmatch(answer)
    return (answer, 0, 0) if found is None else (found[1], int(found[2]), int(found[3]))


class Answers(dict[int, str]):
    def __init__(self, rows: Mapping[int, str]) -> None:
        super().__init__()
        self.costs: dict[int, tuple[int, int]] = {}
        self.used: set[int] = set()
        for rank, answer in rows.items():
            self.put(rank, answer)

    def put(self, rank: int, answer: str) -> None:
        self[rank], *cost = parted(answer)
        self.costs[rank] = cost[0], cost[1]

    def rows(self) -> dict[int, str]:
        return {rank: weighed(told, *self.costs[rank]) if any(self.costs.get(rank, ())) else told for rank, told in self.items()}

    def spent(self) -> tuple[int, int]:
        costs = [self.costs[rank] for rank in self.used & self.costs.keys()]
        return sum(cases for cases, _ in costs), sum(work for _, work in costs)
