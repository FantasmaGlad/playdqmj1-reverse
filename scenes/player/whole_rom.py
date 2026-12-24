from __future__ import annotations

import mmap
from collections.abc import Iterator
from pathlib import Path

from player.cartridge import (
    ARM9_OFFSET, ARM9_SIZE, FILES_OFFSET, FILES_SIZE, OVERLAY_ENTRY, OVERLAYS_OFFSET, OVERLAYS_SIZE,
    part,
)
from player.errors import Refused
from player.memory import OVERLAYS, word

FULL_HEADER = 0x4000
ARM7_OFFSET, ARM7_SIZE = 0x30, 0x3C
NAMES_OFFSET, NAMES_SIZE = 0x40, 0x44
TITLE_OFFSET, USED_SIZE, CHECKSUM = 0x68, 0x80, 0x15E
ADMITTED = (
    ARM9_SIZE, ARM7_OFFSET, NAMES_OFFSET, FILES_OFFSET, OVERLAYS_OFFSET, TITLE_OFFSET, USED_SIZE,
)
TITLE_SIZES = {1: 0x840, 2: 0x940, 3: 0xA40}
ARM9_FOOTER = 12
EMPTY = b"\xff"

Place = tuple[str, int, int]


def checksum(data: bytes) -> int:
    value = 0xFFFF
    for byte in data:
        value ^= byte
        for _ in range(8):
            value = value >> 1 ^ (0xA001 if value & 1 else 0)
    return value


def _fixed_header(header: bytes) -> bytes:
    kept = bytearray(header)
    for at in ADMITTED:
        kept[at:at + 4] = bytes(4)
    kept[CHECKSUM:CHECKSUM + 2] = bytes(2)
    return bytes(kept)


class Layout:
    def __init__(self, rom: mmap.mmap, path: Path) -> None:
        self.rom, self.path = rom, path
        self.header = part(rom, 0, FULL_HEADER, path, "the header")
        table = part(rom, self.field(FILES_OFFSET), self.field(FILES_SIZE), path, "the file table")
        self.files = [(word(table, at), word(table, at + 4)) for at in range(0, len(table) - 7, 8)]
        overlays = part(
            rom, self.field(OVERLAYS_OFFSET), self.field(OVERLAYS_SIZE), path, "the overlay table",
        )
        self.overlay_files = {word(overlays, OVERLAY_ENTRY * k + 24) for k in range(len(OVERLAYS))}

    def field(self, at: int) -> int:
        return word(self.header, at)

    def tables(self) -> list[Place]:
        title = self.field(TITLE_OFFSET)
        version = int.from_bytes(part(self.rom, title, 2, self.path, "the title"), "little")
        if version not in TITLE_SIZES:
            raise Refused(f"{self.path}: a title of version {version}")
        return [
            ("the overlay table", self.field(OVERLAYS_OFFSET), self.field(OVERLAYS_SIZE)),
            ("the program of the ARM7", self.field(ARM7_OFFSET), self.field(ARM7_SIZE)),
            ("the name table", self.field(NAMES_OFFSET), self.field(NAMES_SIZE)),
            ("the title", title, TITLE_SIZES[version]),
        ]

    def places(self) -> Iterator[Place]:
        yield "the header", 0, FULL_HEADER
        size = self.field(ARM9_SIZE) + ARM9_FOOTER
        yield "the program of the ARM9", self.field(ARM9_OFFSET), size
        yield "the file table", self.field(FILES_OFFSET), self.field(FILES_SIZE)
        yield from self.tables()
        for index, (start, end) in enumerate(self.files):
            yield f"file {index}", start, end - start

    def check_gaps(self) -> None:
        reached = 0
        for what, start, size in sorted(self.places(), key=lambda one: one[1]):
            if start < reached or size < 0:
                raise Refused(f"{self.path}: {what} covers another part of the rom")
            if self.rom[reached:start].strip(EMPTY):
                raise Refused(f"{self.path}: bytes of no part of the rom before {what}")
            reached = start + size
        if self.rom[reached:].strip(EMPTY) or reached != self.field(USED_SIZE):
            raise Refused(f"{self.path}: the rom does not end with its last file")


def _same(original: Layout, built: Layout, mine: Place, other: Place) -> None:
    what, start, size = mine
    data = part(original.rom, start, size, original.path, what) if size else b""
    if other[2] != size or built.rom[other[1]:other[1] + size] != data:
        raise Refused(f"{built.path}: {what} is not the one of the original")


def _footer(layout: Layout) -> Place:
    end = layout.field(ARM9_OFFSET) + layout.field(ARM9_SIZE)
    return "the end of the program of the ARM9", end, ARM9_FOOTER


def _compare(original: Layout, built: Layout) -> None:
    if _fixed_header(original.header) != _fixed_header(built.header):
        raise Refused(f"{built.path}: the header differs out of the fields that a build may change")
    told = int.from_bytes(built.header[CHECKSUM:CHECKSUM + 2], "little")
    if checksum(built.header[:CHECKSUM]) != told:
        raise Refused(f"{built.path}: the checksum of the header is wrong")
    built.check_gaps()
    _same(original, built, _footer(original), _footer(built))
    for mine, other in zip(original.tables(), built.tables(), strict=True):
        _same(original, built, mine, other)
    shift = built.field(FILES_OFFSET) - original.field(FILES_OFFSET)
    if [(start + shift, end + shift) for start, end in original.files] != built.files:
        raise Refused(f"{built.path}: the files are not all further by {shift} bytes")
    for index, (start, end) in enumerate(original.files):
        if index not in original.overlay_files:
            what = f"file {index}"
            _same(original, built, (what, start, end - start), (what, start + shift, end - start))


def check_rest(original: Path, built: Path) -> None:
    try:
        with (
            original.open("rb") as one, built.open("rb") as two,
            mmap.mmap(one.fileno(), 0, access=mmap.ACCESS_READ) as mine,
            mmap.mmap(two.fileno(), 0, access=mmap.ACCESS_READ) as other,
        ):
            if len(mine) != len(other):
                raise Refused(f"{built}: the rom has not the size of the original")
            _compare(Layout(mine, original), Layout(other, built))
    except (OSError, ValueError) as error:
        raise Refused(f"{built}: cannot be compared: {error}") from error
