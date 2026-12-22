from __future__ import annotations

from collections import Counter
from collections.abc import Mapping

from harness.arm.addresses import BAG_SIZE, Data
from harness.arm.machine import ArmFault, Machine

EMPTY_PLACE = 0

Stock = Mapping[int, int]


def listed(stock: Stock) -> str:
    return ",".join(f"{item}x{count}" for item, count in sorted(stock.items()) if count)


class Bag:
    def __init__(self, machine: Machine):
        self._machine = machine
        self._empty = 0

    def fill(self, stock: Stock) -> None:
        self._empty = stock.get(EMPTY_PLACE, 0)
        items = [item for item, count in stock.items() if item for _ in range(count)]
        if len(items) > BAG_SIZE:
            raise ArmFault(f"{len(items)} items do not fit in the {BAG_SIZE} places of the bag")
        self.write(bytes(items).ljust(BAG_SIZE, bytes((EMPTY_PLACE,))))

    def read(self) -> bytes:
        return self._machine.read(Data.BAG, BAG_SIZE)

    def write(self, places: bytes) -> None:
        self._machine.write(Data.BAG, places)

    def shown(self) -> str:
        return listed({**Counter(self.read()), EMPTY_PLACE: self._empty})
