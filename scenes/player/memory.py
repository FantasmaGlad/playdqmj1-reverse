from __future__ import annotations

from dataclasses import dataclass

from player.errors import Refused

ARM9, ITCM, DTCM = "arm9", "arm9-itcm", "arm9-dtcm"
OVERLAYS = ("overlay0", "overlay1", "overlay2")
MODULES = (ARM9, ITCM, *OVERLAYS)
PLACES = (*MODULES, DTCM)
MAIN_SIZE = 0x400000


@dataclass(frozen=True)
class Region:
    name: str
    base: int
    size: int

    def holds(self, address: int, count: int) -> bool:
        return self.base <= address and address + count <= self.base + self.size


MAIN = Region("main", 0x02000000, MAIN_SIZE)
FAST_CODE = Region("itcm", 0x01FF8000, 0x8000)
FAST_DATA = Region("dtcm", 0x027E0000, 0x4000)
REGIONS = {region.name: region for region in (MAIN, FAST_CODE, FAST_DATA)}
REGION_OF = {ARM9: MAIN, ITCM: FAST_CODE, DTCM: FAST_DATA, **dict.fromkeys(OVERLAYS, MAIN)}

Memory = dict[str, bytes]


def word(data: bytes, at: int) -> int:
    return int.from_bytes(data[at:at + 4], "little")


def region_at(address: int, count: int) -> Region:
    for region in REGIONS.values():
        if region.holds(address, count):
            return region
    raise Refused(f"{address:#010x}: no memory of the ARM9 there")


@dataclass(frozen=True, order=True)
class Span:
    module: str
    address: int
    size: int

    @property
    def region(self) -> Region:
        return REGION_OF[self.module]

    @property
    def start(self) -> int:
        return self.address - self.region.base

    @property
    def end(self) -> int:
        return self.start + self.size

    def cut(self, memory: Memory) -> bytes:
        return memory[self.region.name][self.start:self.end]

    def text(self) -> str:
        return f"{self.module} {self.address:#010x}"


def span(module: str, address: int, size: int, where: str) -> Span:
    if size < 1 or not REGION_OF[module].holds(address, size):
        raise Refused(f"{where}: {address:#010x}, {size} bytes, is out of the memory of {module}")
    return Span(module, address, size)
