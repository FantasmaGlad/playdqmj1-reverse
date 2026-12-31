from __future__ import annotations

from collections.abc import Collection, Mapping

from unicorn import Uc
from unicorn import arm_const as names

from bench.above import Height, cuts_of, is_raised
from bench.case import Case
from bench.decode import Instruction
from bench.flags import MASK, holds, signed
from bench.machine import Processor
from bench.spans import Cut, Place, Reach
from bench.watch import REGISTER, Gauge, Seen

WORD, HALF = 4, 2
OWED = "owed"
PER_SITE = 64

type Lent = tuple[Seen, int, int, frozenset[int]]
type Cells = Collection[tuple[int, int]]


class Climb(Gauge):
    def __init__(self, processor: Processor, instructions: Mapping[int, Instruction], heights: Mapping[int, Height], is_ours: bool, is_lending: bool) -> None:
        is_thumb = any(each.size == HALF for each in instructions.values())
        super().__init__(processor, 4 if is_thumb else 8)
        self.instructions, self.heights, self.is_ours, self.is_lending = instructions, heights, is_ours, is_lending
        self.held: dict[Cut, tuple[int, int]] = {}
        self.lent: list[Lent] = []
        self.keys = {-(address * PER_SITE + rank): (address, name, reach) for address, height in heights.items() for rank, (name, reach, _) in enumerate(height.names)}
        self.cuts: dict[int, list[Cut]] = {}
        for cut in cuts_of(heights.values()):
            if is_lending or not cut.is_lent:
                self.cuts.setdefault(cut.at, []).append(cut)
        kept = {address for address, height in heights.items() if any(each.cut.at in self.cuts for each in height.reaches)}
        for address in sorted(self.cuts.keys() | kept):
            self._hook(self._on, address)

    @property
    def is_waiting(self) -> bool:
        return not self.is_lending and any(cut.is_lent for cut in cuts_of(self.heights.values()))

    def goal(self, address: int, name: str) -> Seen:
        return ("ours", address, name, 0) if self.is_ours else ("above", address, name)

    def begin(self, case: Case) -> None:
        super().begin(case)
        self.held.clear()
        self.lent.clear()

    def _on(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        found = self.instructions[address]
        if found.is_conditional and not holds(found.condition, uc.reg_read(names.UC_ARM_REG_CPSR)):
            return
        for cut in self.cuts.get(address, ()):
            self.held[cut] = self._source(cut)
        height = self.heights.get(address)
        if height is not None:
            self._measure(height)

    def _source(self, cut: Cut) -> tuple[int, int]:
        if not isinstance(cut.source, Place):
            return cut.source.of(self.register), 0
        place = cut.source
        base = self.register(place.register) if place.register in REGISTER else 0
        index = self.register(place.index) << place.shift if place.index in REGISTER else 0
        address = base + index + place.ahead & MASK
        size = WORD if address % WORD == 0 else HALF
        return int.from_bytes(self.processor.read(address, size), "little"), address

    def _measure(self, height: Height) -> None:
        distance = height.distance(self.register)
        for rank, (name, reach, is_other) in enumerate(height.names):
            if reach.cut not in self.held:
                continue
            value, address = self.held[reach.cut]
            apart = int(not distance) if is_other else distance
            goal, width = self.goal(height.at, name), reach.cut.width
            self.note(-(height.at * PER_SITE + rank), self._in_source(reach, apart) + (signed(value) >> width << width))
            if reach.cut.is_lent:
                wide = (size for size in (HALF, WORD) if 8 * size > width and address % size == 0)
                raised = frozenset(size for size in wide if not apart and is_raised(value & (1 << 8 * size) - 1, width, 8 * size))
                self.lent.append((goal, address, width // 8, raised))
            elif not apart and is_raised(value, width):
                self.now.add(goal)

    @staticmethod
    def _in_source(reach: Reach, distance: int) -> int:
        return reach.sign * (distance >> reach.shift if reach.shift >= 0 else distance << -reach.shift)

    def settle(self, reads: Cells) -> None:
        for goal, address, size, raised in self.lent:
            for wide in (HALF, WORD):
                if wide > size and (address, wide) in reads:
                    self.now.add((OWED, *goal))
                    if wide in raised:
                        self.now.add(goal)
        self.lent.clear()


def is_lent(mine: Cells, others: Cells) -> bool:
    return any(size < WORD and any((address, wide) in others for wide in (HALF, WORD) if wide > size) for address, size in mine)


def owed_in(seen: Collection[Seen]) -> frozenset[Seen]:
    return frozenset(each[1:] for each in seen if each[0] == OWED)
