from __future__ import annotations

import hashlib
import mmap
from collections.abc import Set
from dataclasses import dataclass
from pathlib import Path

from player.errors import Refused
from player.memory import (
    ARM9, DTCM, FAST_CODE, FAST_DATA, ITCM, MAIN, OVERLAYS, REGION_OF, Memory, Span, word,
)

HEADER_SIZE = 0x200
LARGEST_ROM = 128 << 20
ARM9_OFFSET, ARM9_ADDRESS, ARM9_SIZE = 0x20, 0x28, 0x2C
FILES_OFFSET, FILES_SIZE = 0x48, 0x4C
OVERLAYS_OFFSET, OVERLAYS_SIZE = 0x50, 0x54
OVERLAY_ENTRY = 32
COMPRESSED = 1 << 24
AUTOLOAD_POINTERS = 0xB68
AUTOLOAD_ENTRY = 12
LOADED_PROOF = 0x1000


@dataclass(frozen=True)
class Overlay:
    module: str
    address: int
    size: int
    zeroed: int
    offset: int

    @property
    def end(self) -> int:
        return self.address + self.size + self.zeroed


@dataclass(frozen=True)
class Cartridge:
    path: Path
    sha256: str
    header: bytes
    zeroed: tuple[int, int]
    images: dict[str, bytes]
    overlays: dict[str, Overlay]

    @property
    def files_offset(self) -> int:
        return word(self.header, FILES_OFFSET)

    def base_of(self, module: str) -> int:
        return self.overlays[module].address if module in self.overlays else REGION_OF[module].base

    @property
    def fast_code_end(self) -> int:
        return FAST_CODE.base + len(self.images[ITCM]) + self.zeroed[0]

    def image_at(self, place: Span) -> bytes:
        start = place.address - self.base_of(place.module)
        return self.images[place.module][start:start + place.size].ljust(place.size, b"\0")

    def loaded(self, memory: Memory) -> tuple[str, ...]:
        found = [ARM9, ITCM]
        for name, overlay in self.overlays.items():
            start = overlay.address - MAIN.base
            head = self.images[name][:LOADED_PROOF]
            if memory[MAIN.name][start:start + len(head)] == head:
                found.append(name)
        return tuple(found)

    def overlaid(self, place: Span, loaded: Set[str]) -> bool:
        end = place.address + place.size
        others = (self.overlays[name] for name in self.overlays.keys() & loaded - {place.module})
        return any(one.address < end and place.address < one.end for one in others)


def part(rom: mmap.mmap, offset: int, size: int, path: Path, what: str) -> bytes:
    if size < 1 or offset + size > len(rom):
        raise Refused(f"{path}: {what} is out of the rom")
    return rom[offset:offset + size]


def _fast_memories(arm9: bytes, path: Path) -> tuple[dict[str, bytes], tuple[int, int]]:
    first, last, data = (word(arm9, AUTOLOAD_POINTERS + 4 * k) - MAIN.base for k in range(3))
    refused = not 0 < data <= first <= last or last - first != 2 * AUTOLOAD_ENTRY
    if refused or last != len(arm9):
        raise Refused(f"{path}: the fast memories of the ARM9 are not listed as expected")
    images, at = {ARM9: arm9[:data]}, data
    blocks = (first, ITCM, FAST_CODE), (first + AUTOLOAD_ENTRY, DTCM, FAST_DATA)
    for entry, module, region in blocks:
        base, size = word(arm9, entry), word(arm9, entry + 4)
        if base != region.base or size > region.size or at + size > first:
            raise Refused(f"{path}: the block of {module} is not where it should be")
        images[module] = arm9[at:at + size]
        at += size
    if at != first:
        raise Refused(f"{path}: bytes of no memory in the program of the ARM9")
    return images, tuple(word(arm9, entry + 8) for entry, _, _ in blocks)


def _overlay(rom: mmap.mmap, header: bytes, index: int, path: Path) -> tuple[Overlay, bytes]:
    listed = word(header, OVERLAYS_OFFSET) + index * OVERLAY_ENTRY
    entry = part(rom, listed, OVERLAY_ENTRY, path, "an overlay")
    number, address, size, zeroed = (word(entry, 4 * k) for k in range(4))
    file, flags = word(entry, 24), word(entry, 28)
    if number != index or flags & COMPRESSED or not MAIN.holds(address, size + zeroed):
        raise Refused(f"{path}: overlay {index} is not described as expected")
    if file >= word(header, FILES_SIZE) // 8:
        raise Refused(f"{path}: overlay {index} has no file")
    place = part(rom, word(header, FILES_OFFSET) + 8 * file, 8, path, "a file entry")
    offset, end = word(place, 0), word(place, 4)
    if end - offset != size:
        raise Refused(f"{path}: overlay {index} has not the size of its file")
    image = part(rom, offset, size, path, f"overlay {index}")
    return Overlay(OVERLAYS[index], address, size, zeroed, offset), image


def _read(path: Path, rom: mmap.mmap, sha256: str) -> Cartridge:
    header = part(rom, 0, HEADER_SIZE, path, "the header")
    if word(header, ARM9_ADDRESS) != MAIN.base:
        raise Refused(f"{path}: the program of the ARM9 is not at {MAIN.base:#010x}")
    offset, size = word(header, ARM9_OFFSET), word(header, ARM9_SIZE)
    arm9 = part(rom, offset, size, path, "the program of the ARM9")
    images, zeroed = _fast_memories(arm9, path)
    if word(header, OVERLAYS_SIZE) != len(OVERLAYS) * OVERLAY_ENTRY:
        raise Refused(f"{path}: expected {len(OVERLAYS)} overlays")
    overlays = {}
    for index, name in enumerate(OVERLAYS):
        overlays[name], images[name] = _overlay(rom, header, index, path)
    return Cartridge(path.resolve(), sha256, header, zeroed, images, overlays)


def digest(path: Path) -> str:
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    except OSError as error:
        raise Refused(f"{path}: cannot be read: {error}") from error


def identify(path: Path, expected: str) -> Cartridge:
    found = digest(path)
    if found != expected:
        raise Refused(f"{path}: expected the rom {expected}, found {found}")
    try:
        with (
            path.open("rb") as stream,
            mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as rom,
        ):
            if not HEADER_SIZE <= len(rom) <= LARGEST_ROM:
                raise Refused(f"{path}: size out of bounds")
            return _read(path, rom, found)
    except (OSError, ValueError) as error:
        raise Refused(f"{path}: cannot be read: {error}") from error
