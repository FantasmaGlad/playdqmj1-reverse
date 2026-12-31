from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from player.document import Node, distinct, open_document
from player.errors import Refused
from player.memory import MAIN, word

SCHEMA = 1
LARGEST_FILE = 64 << 10
MOST_WORDS = 64
STREAM = Path(__file__).resolve().parents[1] / "stream.json"
BLOCK = 512
MAGIC = 0x4D525453
PLAYER_SIZE = 0x174
RING, BLOCKS, NEXT_BLOCK = 0x28, 0x2C, 0x38
FILE, POSITION, TARGET, ENTRY = 0x80, 0x88, 0x8C, 0xA4
HEADER, FORMAT, DATA, PARTS, PART = 0xA8, 0xC0, 0xD0, 0xD4, 0xD8
FIRST_RING, PLAYED = 0x12C, 0x160
PLAIN_STEREO = 0x020000
MOST_BLOCKS, MOST_COMMANDS = 16, 64
HOLDS = (
    "position", "position-before", "target", "target-end", "first-target", "played",
    "played-before", "place-in-entry", "command",
)


@dataclass(frozen=True)
class Layout:
    words: tuple[tuple[int, str], ...]
    page: int
    page_bytes: int
    commands: int
    ticks: int


@dataclass(frozen=True)
class Place:
    address: int
    size: int


class Playing:
    def __init__(self, memory: bytes, player: int, layout: Layout, rom: Path) -> None:
        self.memory, self.player, self.layout, self.rom = memory, player, layout, rom
        self.played, self.next_block = self.field(PLAYED), self.field(NEXT_BLOCK)
        self.blocks, self.ring = self.field(BLOCKS), self.field(RING)
        self.commands = self._listed()

    def at(self, address: int) -> int:
        return word(self.memory, address - MAIN.base)

    def field(self, offset: int) -> int:
        return self.at(self.player + offset)

    def known(self) -> bool:
        shape = self.field(HEADER) == MAGIC and self.field(FORMAT) & 0xFFFFFF == PLAIN_STEREO
        ring = 0 < self.blocks <= MOST_BLOCKS and self.ring == self.blocks * BLOCK
        filled = self.played % BLOCK == 0 and self.ring <= self.played <= self.field(PART)
        held = ring and MAIN.holds(self.field(FIRST_RING), 2 * self.ring)
        placed = self.next_block < self.blocks and self.commands is not None
        return shape and held and filled and placed and self.field(PARTS) == 1

    def slot(self, track: int, back: int) -> int:
        place = (self.next_block - back) % self.blocks
        return self.field(FIRST_RING) + track * self.ring + place * BLOCK

    def position(self, track: int) -> int:
        start = self.field(FILE) + self.field(ENTRY) + self.field(DATA)
        return start + track * self.field(PART) + self.played

    def _listed(self) -> list[int] | None:
        head, last = (self.at(self.layout.commands + at) for at in (0, 4))
        found, before = [], 0
        while head and len(found) < MOST_COMMANDS:
            if head % 4 or not MAIN.holds(head, 8) or self.at(head) != before:
                return None
            found.append(head)
            before, head = head, self.at(head + 4)
        return found if found and not head and before == last else None

    def _expected(self) -> dict[str, int]:
        end, target = self.position(1), self.slot(1, 1)
        return dict(zip(HOLDS, (
            end, end - BLOCK, target, target + BLOCK, self.slot(0, 1), self.played,
            self.played - BLOCK, self.played - BLOCK + self.field(DATA), self.commands[-1],
        )))

    def _pieces(self) -> list[tuple[int, int]]:
        return [(self.layout.page_bytes, self.position(1) & -BLOCK)] + [
            (self.slot(track, back), self.position(track) - back * BLOCK)
            for track in (0, 1) for back in range(1, self.blocks + 1)
        ]

    def stands(self) -> bool:
        expected = self._expected()
        if self.at(self.layout.page) != self.position(1) & -BLOCK:
            return False
        words = [(self.player + POSITION, "position"), (self.player + TARGET, "target")]
        words += self.layout.words
        if any(self.at(address) != expected[held] for address, held in words):
            return False
        try:
            with self.rom.open("rb") as rom:
                return all(self._read(rom, *piece) for piece in self._pieces())
        except OSError as error:
            raise Refused(f"{self.rom}: cannot be read: {error}") from error

    def _read(self, rom: object, address: int, position: int) -> bool:
        rom.seek(position)
        at = address - MAIN.base
        return rom.read(BLOCK) == self.memory[at:at + BLOCK]

    def places(self) -> list[Place]:
        first = [NEXT_BLOCK, POSITION, TARGET, PLAYED]
        words = [self.player + offset for offset in first]
        words += [address for address, _ in self.layout.words]
        words += [self.layout.page, self.layout.commands, self.layout.commands + 4]
        words += [node + at for node in self.commands for at in (0, 4)]
        pieces = [address for address, _ in self._pieces()]
        return [Place(one, 4) for one in words] + [Place(one, BLOCK) for one in pieces]


def lag(mine: Playing, other: Playing) -> int:
    return other.played - mine.played


def _turned(late: Playing, early: Playing) -> bool:
    turned = late.commands[1:] + late.commands[:1]
    return turned == early.commands and (late.next_block + 1) % late.blocks == early.next_block


def judged(mine: Playing, other: Playing) -> list[Place] | None:
    if abs(lag(mine, other)) != BLOCK or not mine.known() or not other.known():
        return None
    late, early = (mine, other) if mine.played < other.played else (other, mine)
    same = mine.blocks == other.blocks and _turned(late, early)
    if not same or not mine.stands() or not other.stands():
        return None
    ticks = mine.layout.ticks
    passed = early.at(ticks) - late.at(ticks) == 1
    return mine.places() + ([Place(ticks, 4)] if passed else [])


def _whole(node: Node) -> int:
    address = node.address()
    if address % 4 or not MAIN.holds(address, 4):
        raise node.refuse("a whole word of the main memory is expected")
    return address


def _proven(node: Node, *more: str) -> dict[str, Node]:
    fields = node.table({"address", "proof", *more})
    fields["proof"].text()
    return fields


def _word(node: Node) -> tuple[int, str]:
    fields = _proven(node, "holds")
    return _whole(fields["address"]), fields["holds"].one_of(HOLDS)


def _layout(node: Node) -> Layout:
    names = {"schema", "words", "page", "commands", "ticks"}
    fields = node.table(names)
    fields["schema"].integer(SCHEMA, SCHEMA)
    words = tuple(_word(one) for one in fields["words"].items(1, MOST_WORDS))
    distinct(fields["words"], [address for address, _ in words])
    page = _proven(fields["page"], "bytes")
    commands, ticks = (
        _whole(_proven(fields[name])["address"]) for name in ("commands", "ticks")
    )
    if not MAIN.holds(_whole(page["bytes"]), BLOCK):
        raise node.refuse("a place goes out of the main memory")
    return Layout(words, _whole(page["address"]), _whole(page["bytes"]), commands, ticks)


def load_stream(path: Path = STREAM) -> Layout:
    return open_document(path, LARGEST_FILE, _layout)
