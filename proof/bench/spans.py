from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, replace

from bench.flags import MASK, Operand, signed
from bench.types import Kind

BITS, SIGN = 32, 1 << 31
MOST_REACHES = 8
CASTS = 24


@dataclass(frozen=True)
class Place:
    register: int
    index: int | None
    shift: int
    ahead: int


@dataclass(frozen=True)
class Cut:
    at: int
    source: Operand | Place
    width: int
    is_lent: bool = False


FORGOTTEN = Cut(0, Operand(None), 1)


@dataclass(frozen=True)
class Reach:
    cut: Cut
    shift: int = 0
    sign: int = 1
    add: int | None = 0
    is_firm: bool = True
    low: int = -SIGN
    high: int = MASK
    is_moved: bool = False

    def is_open(self, wanted: int | None) -> bool:
        if wanted is None or self.add is None or not 0 <= self.shift < BITS:
            return True
        width, aimed = self.cut.width, self.sign * (wanted - self.add) & MASK
        low = aimed >> self.shift & (1 << width) - 1
        first, last = -((low - self.low) >> width), self.high - low >> width
        copied = -1 if low >> width - 1 else 0
        return any(each not in (0, copied) for each in range(first, min(last, first + 3) + 1))


@dataclass(frozen=True)
class Span:
    low: int = -SIGN
    high: int = MASK
    reaches: frozenset[Reach] = frozenset()
    is_moved: bool = False

    @property
    def is_fixed(self) -> bool:
        return self.low == self.high

    def holds(self, value: int) -> bool:
        return any(self.low <= each <= self.high for each in (value & MASK, signed(value)))

    def fits(self, width: int) -> bool:
        return 0 <= self.low and self.high < 1 << width or -(1 << width - 1) <= self.low and self.high < 1 << width - 1

    def cut(self, cut: Cut, is_firm: bool = True) -> Span:
        if self.fits(cut.width):
            return self
        kept = {each for each in self.reaches if each.cut == FORGOTTEN or each.cut.width + each.shift < cut.width}
        return Span(reaches=frozenset((*kept, Reach(cut, is_firm=is_firm, low=self.low, high=self.high, is_moved=self.is_moved))))

    def within(self, low: int, high: int) -> Span:
        if low <= self.low and self.high <= high:
            return self
        return replace(self, low=low, high=high)

    def left(self, by: int) -> Span:
        moved = [replace(each, shift=each.shift + by, add=None if each.add is None else each.add << by) for each in self.reaches]
        return spanning(self.low << by, self.high << by, moved)

    def right(self, by: int, is_signed: bool) -> Span:
        moved = [replace(each, shift=each.shift - by, add=None if each.add else each.add, is_firm=True) for each in self.reaches]
        alive = [each for each in moved if each.cut == FORGOTTEN or each.cut.width + each.shift > 0]
        if is_signed:
            low, high = (self.low, self.high) if self.high < SIGN else (-SIGN, SIGN - 1)
        else:
            low, high = (self.low, self.high) if self.low >= 0 else (0, MASK)
        return spanning(low >> by, high >> by, alive)

    def turned(self) -> Span:
        reaches = [replace(each, sign=-each.sign, add=None if each.add is None else -each.add) for each in self.reaches]
        return Span(-self.high, -self.low, frozenset(reaches))

    def plus(self, other: Span) -> Span:
        pairs = (self, other), (other, self)
        reaches = [
            replace(each, add=each.add + by.low if by.is_fixed and each.add is not None else None) for value, by in pairs for each in value.reaches
        ]
        found = spanning(self.low + other.low, self.high + other.high, reaches)
        is_moved = any(by.is_fixed and by.low and not value.is_fixed for value, by in pairs)
        return replace(found, is_moved=True) if is_moved else found

    def times(self, other: Span) -> Span:
        ends = [first * second for first in (self.low, self.high) for second in (other.low, other.high)]
        return spanning(min(ends), max(ends), ())

    def mixed(self, other: Span) -> Span:
        reaches = [replace(each, add=None) for each in self.reaches | other.reaches]
        if min(self.low, other.low) < 0:
            width = next(each for each in range(1, BITS + 2) if all(-(1 << each - 1) <= by.low and by.high < 1 << each - 1 for by in (self, other)))
            return spanning(-(1 << width - 1), (1 << width - 1) - 1, reaches) if width <= BITS else spanning(-SIGN, MASK, reaches)
        return spanning(0, (1 << max(self.high.bit_length(), other.high.bit_length())) - 1, reaches)

    def masked(self, mask: int) -> Span:
        high = min(self.high, mask) if self.low >= 0 else mask
        return Span(0, high, self.reaches)

    def widened(self) -> Span:
        return Span(reaches=frozenset(replace(each, add=None, low=-SIGN, high=MASK) for each in self.reaches))

    def joined(self, other: Span) -> Span:
        return spanning(min(self.low, other.low), max(self.high, other.high), self.reaches | other.reaches)


def spanning(low: int, high: int, reaches: Collection[Reach]) -> Span:
    held = sorted((each for each in reaches if abs(each.shift) < BITS and each.cut != FORGOTTEN), key=repr)
    is_whole = len(held) <= MOST_REACHES and all(each.cut != FORGOTTEN for each in reaches)
    kept = frozenset(held[:MOST_REACHES] if is_whole else (*held[:MOST_REACHES], Reach(FORGOTTEN, add=None)))
    if low < -SIGN or high > MASK or high - low > MASK or low < 0 and high >= SIGN:
        return Span(reaches=kept)
    return Span(low, high, kept)


@dataclass(frozen=True)
class Frame:
    offset: int


ANY = Span()
type Held = Span | Frame


def span_of(value: Held | None) -> Span:
    return value if isinstance(value, Span) else ANY


def span_within(kind: Kind) -> Span:
    return Span(kind.low, kind.high) if kind.form == "integer" and kind.high < MASK else ANY


def one(value: int) -> Span:
    return Span(value, value)
