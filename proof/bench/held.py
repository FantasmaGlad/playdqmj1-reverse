from __future__ import annotations

from dataclasses import dataclass, replace

from capstone import arm

from bench.flags import MASK, signed


@dataclass(frozen=True)
class Fixed:
    value: int
    is_place: bool = False


@dataclass(frozen=True)
class Linear:
    origin: int
    sign: int = 1
    add: int = 0
    shift: int = 0

    def root(self, value: int) -> int:
        scaled = value >> self.shift if self.shift > 0 else value << -self.shift
        return signed(self.sign * (scaled - self.add) & MASK)

    def given(self, value: int) -> int:
        held = self.sign * value + self.add
        return held << self.shift if self.shift > 0 else held >> -self.shift

    def moved(self, by: int) -> Linear | None:
        if self.shift > 0 and by % (1 << self.shift):
            return None
        return replace(self, add=self.add + (by >> self.shift if self.shift > 0 else by << -self.shift))


@dataclass(frozen=True)
class Inside:
    base: int
    index: Linear
    scale: int


@dataclass(frozen=True)
class Table:
    first: int
    stride: int
    size: int
    count: int


@dataclass(frozen=True)
class Stacked:
    is_indexed: bool = False


@dataclass(frozen=True)
class Guard:
    test: int
    count: int
    taken: frozenset[int]
    passed: frozenset[int]


type Value = Fixed | Linear | Inside | Stacked


@dataclass(frozen=True)
class Under:
    condition: int
    value: Value
    otherwise: Value


type Held = dict[int, Value | Under]


def plain(value: Value | Under) -> Value:
    return value.otherwise if isinstance(value, Under) else value


def folded(kind: int, first: int, second: int) -> int | None:
    results = {
        arm.ARM_INS_ADD: first + second, arm.ARM_INS_SUB: first - second, arm.ARM_INS_ORR: first | second,
        arm.ARM_INS_EOR: first ^ second, arm.ARM_INS_BIC: first & ~second, arm.ARM_INS_AND: first & second,
    }
    return results.get(kind)
