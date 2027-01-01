from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field

from player.built import Built, Written, differing
from player.cartridge import Cartridge
from player.exclusion import DEAD, STACK, STREAM, Exclusion, Side, reconciled
from player.memory import DTCM, REGIONS, Span, region_at, word
from player.scene import Scene
from player.session import STATE, Checkpoint, counters
from player.stream import Playing, judged, lag, load_stream

SHOWN_WORDS = 8


@dataclass(frozen=True)
class Finding:
    what: str
    count: int
    words: tuple[tuple[int, int, int], ...] = ()


@dataclass(frozen=True)
class Placed:
    span: Span
    original: bytes
    data: bytes


@dataclass
class Used:
    checkpoints: int = 0
    most_bytes: int = 0
    live_words: int = 0


@dataclass
class Rules:
    original: Cartridge
    scene: Scene
    built: Built | None = None
    used: dict[str, Used] = field(default_factory=dict)
    pointers: int = 0
    written: str | None = None
    apart: int | None = None

    def __post_init__(self) -> None:
        self.exclusions = self.scene.exclusions if self.built else ()
        self.used.update((one.name, Used()) for one in self.exclusions)
        self._layout = (
            load_stream() if any(one.rule == STREAM for one in self.exclusions) else None
        )
        self._counters = sorted(counters(self.built)) if self.built else []
        writes = self.built.writes if self.built else ()
        pieces = [piece for one in writes for piece in without_counters(one, self._counters)]
        self._code = [
            Placed(one.span, self.original.image_at(one.span), one.data) for one in pieces
        ]

    @property
    def watched(self) -> Exclusion | None:
        return next((one for one in self.exclusions if one.watched), None)

    def set_aside(self) -> dict[str, int]:
        code = sum(one.span.size for one in self._code)
        return {"code": code, "counters": 4 * len(self._counters), "pointers": self.pointers}

    def memory(self, left: Checkpoint, right: Checkpoint) -> list[Finding]:
        findings = []
        theirs = {name: bytearray(data) for name, data in right.memory.items()}
        for one in self._code:
            findings += _set_code_aside(one, left, right, theirs)
        for address in self._counters:
            region = region_at(address, 4)
            at = address - region.base
            theirs[region.name][at:at + 4] = bytes(4)
        for one in self.exclusions:
            if one.watched and self.written:
                continue
            if one.rule == STREAM:
                self._follow_stream(one, left, right, theirs[one.span.region.name])
                continue
            if one.span.module == DTCM or not self.original.overlaid(one.span, set(left.modules)):
                self._exclude(one, left, right, theirs)
        for name, mine in left.memory.items():
            self._follow_code(mine, theirs[name], left.modules)
            findings += compare_region(name, mine, bytes(theirs[name]))
        return findings

    def _follow_code(self, mine: bytes, other: bytearray, modules: tuple[str, ...]) -> None:
        moved = {} if self.built is None else {
            one.address | thumb: one.placed | thumb if one.keeps_its_entry else one.entry
            for one in self.built.functions for thumb in (0, 1) if one.module in modules
        }
        for at in sorted({place & ~3 for place in differing(mine, bytes(other))}) if moved else ():
            if moved.get(word(mine, at)) == word(other, at):
                other[at:at + 4] = mine[at:at + 4]
                self.pointers += 1

    def _follow_stream(
        self, one: Exclusion, left: Checkpoint, right: Checkpoint, theirs: bytearray
    ) -> None:
        name, player, layout = one.span.region.name, one.span.address, self._layout
        whole = self.scene.start.kind != STATE
        rom = self.built.cartridge.path if whole else self.original.path
        mine = Playing(left.memory[name], player, layout, self.original.path)
        other = Playing(right.memory[name], player, layout, rom)
        if not lag(mine, other):
            return
        lasting, self.apart = self.apart == left.index - 1, left.index
        hidden = 0
        for place in () if lasting else judged(mine, other) or ():
            start = place.address - one.span.region.base
            kept = mine.memory[start:start + place.size]
            hidden += sum(x != y for x, y in zip(kept, theirs[start:start + place.size]))
            theirs[start:start + place.size] = kept
        if hidden:
            used = self.used[one.name]
            used.checkpoints += 1
            used.most_bytes = max(used.most_bytes, hidden)

    def _exclude(
        self, one: Exclusion, left: Checkpoint, right: Checkpoint, theirs: dict[str, bytearray]
    ) -> None:
        name, ends = one.span.region.name, slice(one.span.start, one.span.end)
        mine, other = left.memory[name][ends], bytes(theirs[name][ends])
        if mine == other:
            return
        kept = self._kept(one, left, right, mine, other)
        hidden = sum(x != y for x, y in zip(kept, other))
        if hidden:
            used = self.used[one.name]
            used.checkpoints += 1
            used.most_bytes = max(used.most_bytes, hidden)
            theirs[name][ends] = kept
            if one.rule == STACK:
                live = _live(one, left, right)
                words = {at & ~3 for at in differing(mine, other) if at >= live}
                used.live_words = max(used.live_words, len(words))

    def _kept(
        self, one: Exclusion, left: Checkpoint, right: Checkpoint, mine: bytes, other: bytes
    ) -> bytes:
        if one.rule == DEAD:
            live = _live(one, left, right)
            return mine[:live] + other[live:]
        built = self.built.cartridge
        return reconciled(
            one, Side(mine, self.original.header, self.original.files_offset),
            Side(other, built.header, built.files_offset),
        )


def _live(one: Exclusion, left: Checkpoint, right: Checkpoint) -> int:
    return max(0, min(left.live_stack(one), right.live_stack(one)) - one.span.address)


def _set_code_aside(
    one: Placed, left: Checkpoint, right: Checkpoint, theirs: dict[str, bytearray]
) -> list[Finding]:
    mine, held = one.span.cut(left.memory), one.span.cut(right.memory)
    if mine == one.original and held == one.data:
        theirs[one.span.region.name][one.span.start:one.span.end] = mine
        return []
    first, back = one.span.start, []
    for at in range(first & ~3, one.span.end, 4):
        low, high = max(at, first), min(at + 4, one.span.end)
        ends = slice(low - first, high - first)
        if mine[ends] == one.original[ends] and held[ends] == one.data[ends]:
            theirs[one.span.region.name][low:high] = mine[ends]
        elif held[ends] == one.original[ends] and one.span.module in right.modules:
            back.append(low + one.span.region.base)
    if not back:
        return []
    where = f"{one.span.module} {back[0]:#010x}"
    return [Finding(f"the original code is back at {where}, in words", len(back))]


def without_counters(one: Written, addresses: Iterable[int]) -> list[Written]:
    pieces = [one]
    for address in addresses:
        pieces = [part for piece in pieces for part in _around(piece, address)]
    return pieces


def _around(piece: Written, address: int) -> list[Written]:
    first, last = piece.span.address, piece.span.address + len(piece.data)
    if address + 4 <= first or address >= last:
        return [piece]
    sides = (first, max(address, first)), (min(address + 4, last), last)
    return [
        Written(Span(piece.span.module, low, high - low), piece.data[low - first:high - first])
        for low, high in sides if low < high
    ]


def compare_region(name: str, mine: bytes, other: bytes) -> list[Finding]:
    if len(mine) != len(other):
        return [Finding(f"{name} memory, of another size", 1)]
    if mine == other:
        return []
    base = REGIONS[name].base if name in REGIONS else 0
    places = list(differing(mine, other))
    first = sorted({at & ~3 for at in places})[:SHOWN_WORDS]
    words = tuple((base + at, word(mine, at), word(other, at)) for at in first)
    return [Finding(f"{name} memory", len(places), words)]
