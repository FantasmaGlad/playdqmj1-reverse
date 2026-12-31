from __future__ import annotations

from collections.abc import Collection

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, Uc
from unicorn import arm_const as names

from bench.machine import CEILING, FLOOR, Processor

DEEP = "ours stack"

type Way = tuple[int, int, int]


class Deeper:
    def __init__(self, processor: Processor, sites: Collection[int]) -> None:
        self.processor, self.sites = processor, sites
        self.first: dict[Way, int] = {}
        if sites:
            processor.hook(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self._on, FLOOR, CEILING - 1)

    def _on(self, uc: Uc, _access: int, address: int, _size: int, _value: int, _data: object) -> None:
        at = uc.reg_read(names.UC_ARM_REG_PC)
        if at in self.sites and self.processor.owns(address):
            top = self.processor.top
            way = at, uc.reg_read(names.UC_ARM_REG_LR), uc.reg_read(names.UC_ARM_REG_SP) - top
            self.first.setdefault(way, address - top)

    def now(self) -> set[tuple]:
        return {(DEEP, way, offset) for way, offset in self.first.items()}


def moving(seen: Collection[tuple]) -> set[int]:
    offsets: dict[Way, set[int]] = {}
    for each in seen:
        if each[0] == DEEP:
            offsets.setdefault(each[1], set()).add(each[2])
    return {way[0] for way, held in offsets.items() if len(held) > 1}
