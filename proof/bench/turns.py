from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

from capstone import arm

from bench.flags import MASK, Operand, shifted, signed
from bench.held import Fixed, Inside, Linear, Value

KINDS = {
    arm.ARM_INS_LSL: arm.ARM_SFT_LSL, arm.ARM_INS_LSR: arm.ARM_SFT_LSR, arm.ARM_INS_ASR: arm.ARM_SFT_ASR,
    arm.ARM_INS_ROR: arm.ARM_SFT_ROR,
}
BY_REGISTER = arm.ARM_SFT_ASR_REG - arm.ARM_SFT_ASR
BITWISE = frozenset((
    arm.ARM_INS_AND, arm.ARM_INS_BIC, arm.ARM_INS_ORR, arm.ARM_INS_EOR, arm.ARM_INS_MOV, arm.ARM_INS_MVN, arm.ARM_INS_TST, *KINDS,
))
JOINING = frozenset((arm.ARM_INS_ORR, arm.ARM_INS_EOR))
BITS, SIGN = 32, 1 << 31
MOST_PICKED, MOST_MIXED, MOST_HOLES = 8, 3, 16
BIT, PICKED, SAME = "bit-", "mask-", "same-"
REFINED = (BIT, PICKED, SAME)


@dataclass(frozen=True)
class Turned:
    sites: frozenset[int]


@dataclass(frozen=True)
class Turn:
    kind: int
    constants: frozenset[int]
    index: Linear | None
    scale: int
    register: int

    def root(self, rank: int) -> int:
        return rank if self.index is None else self.index.root(rank >> self.scale)

    @property
    def step(self) -> int:
        return 1 << self.scale if self.index is None else 1 << max(self.index.shift, self.scale)

    def telling(self, window: int, is_wide: bool) -> tuple[set[int], int]:
        step = self.step
        kept = [each for each in self.constants if not is_wide or self.kind != arm.ARM_SFT_LSL and not _is_run(each)]
        left = {rank: [shifted(each, self.kind, rank) & window for each in kept] for rank in range(0, BITS, step)}
        lives = {rank for rank, held in left.items() if any(held)}
        top = max(lives, default=-step) + step
        if all(each.bit_count() < 2 for held in left.values() for each in held):
            return {rank + by for rank in lives for by in (-step, 0, step)}, top
        return set(range(0, top + 1, step)), top


@dataclass(frozen=True)
class Test:
    left: Linear
    value: int

    def highest(self, is_strict: bool) -> int:
        if self.left.shift > 0:
            return self.left.root(self.value - is_strict)
        return self.left.root(self.value + (not is_strict)) - 1


@dataclass(frozen=True)
class Fine:
    source: Operand
    wanted: Mapping[int, str]
    pick: Aimed | None = None

    def value(self, registers: Callable[[int], int]) -> int:
        held = self.source.of(registers)
        return held & 255 if self.pick is None else signed(held)

    def told(self, value: int) -> str:
        return f"{BIT}{value}" if self.pick is None else self.pick.told(value)


@dataclass(frozen=True)
class Pick:
    at: int
    source: Operand
    mask: int
    value: Value

    @property
    def holes(self) -> list[int]:
        return _bits(~self.mask & (1 << self.mask.bit_length()) - 1)

    def told(self, value: int, aimed: int = 0) -> str:
        apart = (value ^ aimed) & self.mask
        if apart:
            return f"{PICKED}{apart.bit_length() - 1}" if apart.bit_count() == 1 else ""
        return f"{SAME}{sum((value >> bit & 1) << rank for rank, bit in enumerate(self.holes))}"

    def beside(self, aimed: int, holds: Callable[[Pick, int], bool]) -> set[int]:
        lowest, top = (self.mask & -self.mask).bit_length() - 1, self.mask.bit_length()
        ends = (aimed | 1 << bit for bit in (lowest - 1, top) if 0 <= bit < BITS)
        return {signed(each) for each in ends if holds(self, each)}

    def wanted(self, aimed: int, holds: Callable[[Pick, int], bool]) -> dict[int, str]:
        holes, bits = self.holes, _bits(self.mask)
        values = [each for each in (aimed ^ 1 << bit for bit in bits) if holds(self, each)]
        if len(bits) <= MOST_PICKED:
            values = [aimed ^ 1 << bit for bit in bits] if not aimed or aimed == self.mask and not _is_run(aimed) else []
        elif len(holes) > MOST_MIXED:
            values += [aimed, aimed | sum(1 << bit for bit in holes)] if len(holes) <= MOST_HOLES else []
        else:
            values += [aimed | sum(1 << bit for rank, bit in enumerate(holes) if mixed >> rank & 1) for mixed in range(1 << len(holes))]
        return {signed(value): self.told(value, aimed) for value in values}


@dataclass(frozen=True)
class Aimed:
    pick: Pick
    aimed: int

    def told(self, value: int) -> str:
        return self.pick.told(value, self.aimed)


def _bits(value: int) -> list[int]:
    return [bit for bit in range(BITS) if value >> bit & 1]


def _is_run(value: int) -> bool:
    return not value & value + (value & -value)


class Turns:
    def __init__(self) -> None:
        self.among: dict[int, frozenset[int] | None] = {}
        self.clear()

    def clear(self) -> None:
        self.sites: dict[int, Turn] = {}
        self.rows: dict[int, tuple[int, int]] = {}
        self.windows: dict[int, int] = {}
        self.wide: set[int] = set()
        self.tests: dict[int, dict[int, Test]] = {}
        self.tops: dict[int, Test] = {}
        self.masked: dict[int, tuple[Pick, Linear]] = {}
        self.picks: dict[int, Aimed] = {}

    def _known(self, value: object) -> frozenset[int] | None:
        if isinstance(value, Fixed):
            return None if value.is_place else frozenset((value.value,))
        return self.among.get(value.origin) if isinstance(value, Linear) and value == Linear(value.origin) else None

    def joined(self, first: Value | Turned, second: Value | Turned, otherwise: Value) -> Value | Turned:
        sites = [each.sites for each in (first, second) if isinstance(each, Turned)]
        if sites:
            return Turned(frozenset().union(*sites))
        if isinstance(otherwise, Linear):
            held = [self._known(each) for each in (first, second) if each != otherwise]
            before = self.among.get(otherwise.origin, frozenset())
            self.among[otherwise.origin] = None if before is None or None in held else before.union(*held)
        return otherwise

    def turned(self, at: int, value: Value | Turned, kind: int, register: int, index: Value | Turned, loaded: Mapping[int, int]) -> Turned | None:
        constants = self._known(value)
        if constants is None:
            if isinstance(value, Linear) and value == Linear(value.origin) and value.origin in loaded:
                self.rows[at] = loaded[value.origin], register
            self.look(value)
            return None
        held, scale = (index.index, index.scale) if isinstance(index, Inside) and not index.base else (index, 0)
        self.sites[at] = Turn(kind, constants, held if isinstance(held, Linear) else None, scale, register)
        return Turned(frozenset((at,)))

    def look(self, value: object, window: int = MASK) -> None:
        for site in value.sites if isinstance(value, Turned) else ():
            if window == MASK:
                self.wide.add(site)
            else:
                self.windows[site] = self.windows.get(site, 0) | window

    def combined(self, kind: int, left: Value | Turned, right: Value | Turned) -> Turned | None:
        value, other = (left, right) if isinstance(left, Turned) else (right, left)
        if kind in JOINING:
            return Turned(value.sites | (other.sites if isinstance(other, Turned) else frozenset()))
        window = MASK
        if isinstance(other, Fixed) and kind == arm.ARM_INS_AND:
            window = other.value
        elif isinstance(other, Fixed) and kind == arm.ARM_INS_BIC and value is left:
            window = ~other.value & MASK
        self.look(value, window)
        self.look(other)
        return None

    def cut(self, value: Turned, kind: int, by: int) -> None:
        self.look(value, {arm.ARM_SFT_LSL: MASK >> by, arm.ARM_SFT_LSR: MASK << by & MASK, arm.ARM_SFT_ASR: MASK << by & MASK}.get(kind, MASK))

    def signs(self, value: object, at: int) -> None:
        for site in value.sites if isinstance(value, Turned) else ():
            is_own = site == at and self.sites[at].kind == arm.ARM_SFT_LSL
            self.look(Turned(frozenset((site,))), SIGN if is_own else MASK)

    def pick(self, at: int, source: Operand | None, mask: int, value: Value | Turned, result: object) -> None:
        if source is None or isinstance(value, Turned) or mask.bit_count() in (0, 1, BITS):
            return
        self.picks[at] = Aimed(Pick(at, source, mask, value), 0)
        if isinstance(result, Linear):
            self.masked[result.origin] = self.picks[at].pick, result

    def compare(self, at: int, left: Linear, value: int) -> None:
        pick, held = self.masked.get(left.origin, (None, left))
        aimed = value - left.given(0) + held.given(0) & MASK
        if pick is not None and (left.sign, left.shift) == (held.sign, held.shift) and not aimed & ~pick.mask:
            self.picks[at] = Aimed(pick, aimed)

    def lives(self, at: int) -> frozenset[int]:
        turn, window = self.sites[at], MASK if at in self.wide else self.windows.get(at, MASK)
        return frozenset(rank for rank in range(BITS) if any(shifted(each, turn.kind, rank) & window for each in turn.constants))

    def guards(self, at: int) -> Iterator[tuple[int, Test]]:
        index = self.sites[at].index
        if index is not None:
            yield from self.tests.get(index.origin, {}).items()

    def ranks(self, at: int, highest: list[int]) -> list[int]:
        turn, index = self.sites[at], self.sites[at].index
        told = [turn.telling(self.windows[at], False)] if at in self.windows else []
        if at in self.wide or not told:
            told.append(turn.telling(MASK, True))
        found, top = set().union(*(ranks for ranks, _ in told)), max(top for _, top in told)
        if index is not None and index.origin in self.tops:
            highest = [*highest, self.tops[index.origin].highest(False)]
        if not highest or index is None:
            found.discard(top)
            return sorted(found & set(range(BITS)))
        return sorted(rank for rank in found & set(range(BITS)) if turn.root(rank) <= min(highest))

    def fine(self, admitted: Callable[[int, int, Test], list[int]], readers: Callable[[int], bool], holds: Callable[[Pick, int], bool]) -> tuple[dict[int, Fine], set[int]]:
        found, constants = {}, set()
        for at, turn in self.sites.items():
            highest = [each for test, limit in self.guards(at) for each in admitted(at, test, limit)]
            ranks = self.ranks(at, highest)
            if ranks:
                found[at] = Fine(Operand(turn.register), {rank: f"{BIT}{rank}" for rank in ranks})
                constants |= {turn.root(rank) for rank in ranks}
        for at, each in self.picks.items():
            wanted = each.pick.wanted(each.aimed, holds) if readers(at) else {}
            if wanted:
                found[at] = Fine(each.pick.source, wanted, each)
                constants |= {each.pick.value.root(value) for value in wanted.keys() | each.pick.beside(each.aimed, holds) if isinstance(each.pick.value, Linear)}
        return found, {signed(each & MASK) for each in constants}
