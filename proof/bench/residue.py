from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

from capstone import CS_AC_READ, arm

from bench.decode import CALLS, PC, Words
from bench.flags import MASK
from bench.flowing import HALVED, NARROW, SHIFTS, Flowing, State
from bench.ours import Ours
from bench.program import OURS, Placed
from bench.spans import ANY, BITS, Frame, Held, Reach, span_of

NARROWEST, WIDEST = 8, 16
COMPARED = frozenset((arm.ARM_INS_CMP, arm.ARM_INS_CMN, arm.ARM_INS_TEQ, arm.ARM_INS_TST))
MASKED = frozenset((arm.ARM_INS_AND, arm.ARM_INS_TST, arm.ARM_INS_BIC))

type Cutting = tuple[int, int]


class Residue:
    def __init__(self, placed: Placed) -> None:
        self.placed, ours = placed, Ours(placed)
        self.flowing, self.instructions, self.following = ours.flowing, ours.instructions, ours.values.following

    def cuts(self) -> set[Cutting]:
        return {each for address, state in self.flowing.states.items() if address in self.instructions for each in self._at(address, state)}

    def loads(self) -> set[Cutting]:
        return {each for address, state in self.flowing.states.items() if address in self.instructions for each in self._loaded(address, state)}

    def _at(self, address: int, state: State) -> Iterator[Cutting]:
        raw = self.instructions[address].raw
        value = self.flowing.value(state, raw)
        is_told = raw.update_flags or raw.id in COMPARED
        for reach in span_of(value).reaches:
            if self._is_low(reach, is_told):
                yield reach.cut.at, reach.cut.width
        if raw.id in HALVED:
            for each in raw.operands[1:3]:
                if not span_of(state.get(each.reg)).fits(WIDEST):
                    yield address, WIDEST

    def _is_low(self, reach: Reach, is_told: bool) -> bool:
        cut = reach.cut
        if cut.is_lent or not NARROWEST <= cut.width <= WIDEST or cut.at not in self.instructions:
            return False
        if reach.shift:
            return is_told and reach.add is not None and reach.shift + cut.width == BITS
        return self._is_mask_low(cut.at)

    def _is_mask_low(self, address: int) -> bool:
        raw = self.instructions[address].raw
        if raw.id not in MASKED:
            return True
        held = (span_of(self.flowing.operand(self.flowing.states[address], raw, each)) for each in reversed(raw.operands[-2:]))
        kept = next(each.low for each in held if each.is_fixed) & MASK
        kept = kept ^ MASK if raw.id == arm.ARM_INS_BIC else kept
        return not kept & kept + 1

    def _loaded(self, address: int, state: State) -> Iterator[Cutting]:
        raw = self.instructions[address].raw
        size = NARROW.get(raw.id, (4, False))[0]
        if size == 4:
            return
        place = next(each.mem for each in raw.operands if each.type == arm.ARM_OP_MEM)
        base = state.get(place.base, ANY)
        is_own = not isinstance(base, Frame) and base.is_fixed and OURS <= base.low & MASK < OURS + len(self.placed.content)
        if place.base != PC and not is_own and not self._is_picked(address, (1 << 8 * size) - 1):
            yield address, 8 * size

    def _after(self, load: int) -> Flowing:
        first = self.instructions[load]
        if not first.is_conditional:
            return self.flowing
        aimed = {target for address, each in self.instructions.items() for target in self.following(each) if target != address + each.size}
        together, address = {load: replace(first, condition=arm.ARM_CC_AL)}, load + first.size
        while address in self.instructions and address not in aimed:
            found = self.instructions[address]
            if found.condition == first.condition:
                together[address] = replace(found, condition=arm.ARM_CC_AL)
            if found.raw.update_flags or found.raw.id in COMPARED | CALLS:
                break
            address += found.size
        return Flowing(self.instructions | together, self.following, Words(self.placed.content, OURS), {load: ()}, self.flowing.known)

    @staticmethod
    def _read(flowing: Flowing, state: State, raw: arm.CsInsn) -> Iterator[Held]:
        for operand in raw.operands:
            if operand.type == arm.ARM_OP_MEM:
                yield from (state.get(each, ANY) for each in (operand.mem.base, operand.mem.index) if each)
            elif operand.access & CS_AC_READ or operand.type == arm.ARM_OP_IMM:
                yield flowing.operand(state, raw, operand)

    def _is_picked(self, load: int, whole: int) -> bool:
        masks, flowing = [], self._after(load)
        for address, state in flowing.states.items():
            raw = self.instructions[address].raw if address in self.instructions else None
            if raw is None or raw.id in SHIFTS:
                continue
            for value in self._read(flowing, state, raw):
                held = span_of(value)
                by = next((-reach.shift for reach in held.reaches if reach.cut.at == load and reach.cut.is_lent), None)
                if by is None or by < 0 or held.high < whole >> by:
                    continue
                if raw.id not in MASKED:
                    return False
                masks.append(flowing.value(state, raw).high < whole >> by)
        return bool(masks) and all(masks)


