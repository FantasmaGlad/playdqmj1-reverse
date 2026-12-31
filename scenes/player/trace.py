from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import asdict, dataclass

from player.cartridge import Cartridge
from player.emulator import Emulator
from player.errors import EmulatorFault
from player.memory import region_at
from player.scene import Scene
from player.session import EPILOGUE, walk

LONGEST_WATCH = 1 << 16
ARM7 = "arm7"
HEAD = re.compile(r"count=(\d+) dropped=(\d+)")
WORD = "([0-9a-f]{8})"
WRITE = re.compile(rf"(arm9|dma9|arm7):(\d+):{WORD}:([124]):{WORD}:{WORD}:{WORD}")


@dataclass(frozen=True)
class Write:
    source: str
    frame: int
    address: str
    size: int
    pc: str
    caller: str
    value: str


def told_writes(emulator: Emulator) -> tuple[list[Write], int]:
    reply = emulator.ask("writes")
    head, *items = re.split(r" (?=arm9:|dma9:|arm7:)", reply)
    counts, found = HEAD.fullmatch(head), [WRITE.fullmatch(item) for item in items]
    if not counts or not all(found) or int(counts[1]) != len(found):
        raise EmulatorFault(f"{emulator.name}: writes: unreadable reply")
    writes = []
    for source, frame, address, size, value, pc, caller in (one.groups() for one in found):
        hexadecimal = (f"0x{text}" for text in (address, pc, caller, value))
        address, pc, caller, value = hexadecimal
        writes.append(Write(source, int(frame), address, int(size), pc, caller, value))
    return writes, int(counts[2])


def watch(emulator: Emulator, address: int, count: int) -> None:
    region_at(address, count)
    emulator.ask(f"trace {address:08x} {count}")


def written_by_arm9(emulator: Emulator) -> str | None:
    writes, dropped = told_writes(emulator)
    for one in writes:
        if one.source != ARM7:
            return f"the {one.source} wrote {one.address} at picture {one.frame}, from {one.pc}"
    return f"{dropped} writes were lost, by picture {emulator.frame}" if dropped else None


def trace(
    scene: Scene, emulator: Emulator, cartridge: Cartridge, address: int, count: int
) -> Iterator[tuple[list[Write], int]]:
    watch(emulator, address, count)
    for _ in walk(scene, [emulator], [cartridge], (*scene.steps, EPILOGUE)):
        yield told_writes(emulator)


def shown(write: Write, values: bool) -> dict[str, object]:
    fields = asdict(write)
    if not values:
        del fields["value"]
    return fields
