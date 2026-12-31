from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass

from capstone import arm

from bench.decode import Instruction
from bench.flags import CHAINED, MASK, Setter, operand_of, setter_of, shifted, signed
from bench.flowing import SHIFTS, Flowing, State
from bench.spans import Cut, Reach, Span, span_of
from bench.turns import Turns

ABOVE = "above-"
MOST_GATHERED = 64
LOGICAL: dict[int, Callable[[int, int], int]] = {
    arm.ARM_INS_AND: lambda first, second: first & second, arm.ARM_INS_TST: lambda first, second: first & second,
    arm.ARM_INS_BIC: lambda first, second: first & ~second & MASK, arm.ARM_INS_EOR: lambda first, second: first ^ second,
    arm.ARM_INS_TEQ: lambda first, second: first ^ second, arm.ARM_INS_ORR: lambda first, second: first | second,
}
PICKING = frozenset((arm.ARM_INS_AND, arm.ARM_INS_TST, arm.ARM_INS_BIC))

type Registers = Callable[[int], int]


@dataclass(frozen=True)
class Height:
    at: int
    reaches: tuple[Reach, ...]
    distance: Callable[[Registers], int]
    is_picking: bool = False

    @property
    def names(self) -> list[tuple[str, Reach, bool]]:
        sides = (False, True) if self.is_picking else (False,)
        return [(f"{ABOVE}{2 * rank + side}", reach, side) for rank, reach in enumerate(self.reaches) for side in sides]

    @property
    def told(self) -> list[str]:
        return [name for name, reach, _ in self.names if not reach.cut.is_lent]


def is_other_side(name: str) -> bool:
    return bool(int(name.removeprefix(ABOVE)) % 2)


def is_raised(value: int, width: int, whole: int = 32) -> bool:
    high, copied = value >> width, (1 << whole - width) - 1
    return bool(high) and not (high == copied and value >> width - 1 & 1)


def _held(raw: arm.CsInsn) -> Callable[[Registers], int] | None:
    operands = [operand_of(each) for each in raw.operands]
    if len(operands) < 2 or None in operands:
        return None
    first, second = operands[-2:]
    if raw.id in LOGICAL:
        return lambda registers: signed(LOGICAL[raw.id](first.of(registers), second.of(registers)))
    if raw.id in SHIFTS and raw.operands[-1].type == arm.ARM_OP_IMM:
        return lambda registers: signed(shifted(first.of(registers), SHIFTS[raw.id], second.value))
    if raw.id == arm.ARM_INS_MOV or raw.id in SHIFTS and len(operands) == 2:
        return lambda registers: signed(second.of(registers))
    return None


class Heights:
    def __init__(self, flowing: Flowing, on_zero: Collection[int], within: Mapping[int, int], tables: Collection[int], turns: Turns) -> None:
        self.flowing, self.on_zero, self.within, self.tables, self.turns = flowing, on_zero, within, tables, turns

    def of(self, found: Instruction, state: State) -> Iterator[Height]:
        raw, address = found.raw, found.address
        if address in self.tables:
            spans = [span_of(state.get(register)) for register in self._indexes(raw)]
            yield Height(address, _kept([reach for span in spans for reach in span.reaches]), lambda _: 0)
        elif address in self.turns.sites:
            turn, lives = self.turns.sites[address], self.turns.lives(address)
            reaches = _kept(span_of(state.get(turn.register)).reaches)
            yield Height(address, reaches, lambda registers: int(registers(turn.register) & 255 not in lives))
        elif raw.id == arm.ARM_INS_CLZ:
            operand = raw.operands[1]
            yield Height(address, _kept(span_of(self.flowing.operand(state, raw, operand)).reaches), lambda registers: signed(registers(operand.reg)))
        elif address in self.on_zero and raw.id not in CHAINED:
            yield from self._compared(found, state)
        elif address in self.within:
            yield from self._gathered(found, state)

    def _gathered(self, found: Instruction, state: State) -> Iterator[Height]:
        first, last = found.raw.operands[0], self.within[found.address]
        value, held = self.flowing.operand(state, found.raw, first), operand_of(first)
        if not isinstance(value, Span) or held is None:
            return
        moved = [each for each in value.reaches if each.add != 0 or each.is_moved]
        ends = {0, last, *range(min(last, MOST_GATHERED))}
        kept = {reach for end in ends for reach in _kept(moved, end)}
        yield Height(found.address, _kept(kept), lambda registers: max(0, held.of(registers) - last))

    def _compared(self, found: Instruction, state: State) -> Iterator[Height]:
        raw, setter = found.raw, setter_of(found)
        value = self.flowing.value(state, raw)
        if not isinstance(value, Span):
            return
        if setter is not None:
            yield Height(found.address, _kept(value.reaches, 0), _apart(setter))
            return
        held = _held(raw)
        if held is not None:
            is_picking = raw.id in PICKING
            yield Height(found.address, _kept(value.reaches, None if is_picking else 0), held, is_picking)

    @staticmethod
    def _indexes(raw: arm.CsInsn) -> list[int]:
        places = [each.mem for each in raw.operands if each.type == arm.ARM_OP_MEM]
        return [register for place in places for register in (place.base, place.index) if register] or [raw.operands[-1].reg]


def _apart(setter: Setter) -> Callable[[Registers], int]:
    return lambda registers: setter.distance(registers, 0)


def _kept(reaches: Iterable[Reach], wanted: int | None = None) -> tuple[Reach, ...]:
    unique = {(each.cut, each.shift, each.sign): each for each in sorted(reaches, key=repr) if each.is_firm and each.is_open(wanted)}
    return tuple(sorted(unique.values(), key=lambda each: (each.cut.at, each.cut.width, each.shift, each.sign)))


def cuts_of(heights: Iterable[Height]) -> set[Cut]:
    return {reach.cut for height in heights for reach in height.reaches}


def heights_of(
    instructions: Mapping[int, Instruction], flowing: Flowing, on_zero: Collection[int], within: Mapping[int, int], tables: Collection[int], turns: Turns
) -> dict[int, Height]:
    heights = Heights(flowing, on_zero, within, tables, turns)
    found = (each for address in sorted(flowing.states) if address in instructions for each in heights.of(instructions[address], flowing.states[address]))
    return {each.at: each for each in found if each.reaches}
