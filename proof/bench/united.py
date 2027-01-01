from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from bench.inputs import MOST_CELLS
from bench.layout import REGISTERS

if TYPE_CHECKING:
    from bench.case import Case, Cell
    from bench.search import Kept
    from bench.subject import Subject
    from bench.types import Kind
    from bench.watch import Seen

RARE = 0.05
LEAST_COUNTED, WEIGHED_EVERY = 200, 256
CROSSED, HELD, FREE = 0.5, 0.5, 0.9
NEAR_BY = 0x100


@dataclass
class Best:
    reached: frozenset[Seen]
    kept: Kept
    weight: float


def ratable_in(subject: Subject) -> frozenset[Seen]:
    return subject.goals.outcomes | subject.sought | {("near", at, 0) for at in subject.goals.equalities}


class United:
    def __init__(self, rng: random.Random, words: tuple[Kind, ...]) -> None:
        self.rng, self.words = rng, words
        self.counts: Counter[Seen] = Counter()
        self.valid = 0
        self.weights: dict[Seen, float] = {}
        self.best: dict[Seen, Best] = {}
        self.rare: list[Seen] = []

    def note(self, reached: frozenset[Seen], kept: Kept) -> None:
        self.valid += 1
        self.counts.update(reached)
        if self.valid >= LEAST_COUNTED and not self.valid % WEIGHED_EVERY:
            self._weigh()
        rare = [each for each in reached if self.weights.get(each, 1.0)]
        weight = self._weight(reached)
        for each in rare:
            known = self.best.get(each)
            if known is None or (weight, -kept.weight) > (known.weight, -known.kept.weight):
                self.best[each] = Best(reached, kept, weight)

    def _weight(self, reached: frozenset[Seen]) -> float:
        return math.fsum(self.weights.get(each, 1.0) for each in reached)

    def _weigh(self) -> None:
        self.weights = {each: -math.log2(count / self.valid) if count < RARE * self.valid else 0.0 for each, count in self.counts.items()}
        self.best = {each: best for each, best in self.best.items() if self.weights[each]}
        for best in self.best.values():
            best.weight = self._weight(best.reached)
        self.rare = sorted(self.best, key=repr)

    def drawn(self) -> tuple[Kept, Case | None]:
        first, second = (self.best[self.rng.choice(self.rare)].kept for _ in range(2))
        if first is second or self.rng.random() >= CROSSED:
            return first, None
        return first, self.crossed(first.case, second.case)

    def _mixed(self, first: tuple, second: tuple) -> tuple:
        return tuple(self.rng.choice(pair) for pair in zip(first, second, strict=True)) if len(first) == len(second) else first

    def _given(self, first: Case, second: Case) -> tuple[tuple[int, ...], tuple[int, ...]]:
        mine, theirs = ((*case.registers, *case.stack) for case in (first, second))
        mixed = list(self._mixed(mine, theirs))
        for rank, kind in enumerate(self.words[: len(mixed)]):
            if kind.form == "pointer":
                mixed[rank] = mine[rank]
        return tuple(mixed[:REGISTERS]), tuple(mixed[REGISTERS:])

    def _moved(self, cell: Cell, first: Case, second: Case) -> Cell:
        pairs = zip(self.words, (*first.registers, *first.stack), (*second.registers, *second.stack), strict=False)
        for kind, mine, theirs in pairs:
            if kind.form == "pointer" and mine and theirs and theirs <= cell[0] < theirs + max(kind.size, NEAR_BY):
                return cell[0] - theirs + mine, *cell[1:]
        return cell

    def crossed(self, first: Case, second: Case) -> Case:
        held = {cell[0] for cell in first.memory}
        moved = (self._moved(cell, first, second) for cell in second.memory)
        given = {cell[0]: cell for cell in moved if self.rng.random() < (HELD if cell[0] in held else FREE)}
        memory = (*(cell for cell in first.memory if cell[0] not in given), *given.values())[-MOST_CELLS:]
        registers, stack = self._given(first, second)
        return replace(first, registers=registers, stack=stack, answers=self._mixed(first.answers, second.answers), memory=memory)
