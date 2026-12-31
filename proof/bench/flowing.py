from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace

from capstone import arm

from bench.decode import CALLS, PC, Instruction
from bench.flags import MASK, Operand, signed
from bench.spans import ANY, BITS, CASTS, SIGN, Cut, Frame, Held, Place, Span, one, span_of, spanning

SP = arm.ARM_REG_SP
GIVEN = tuple(getattr(arm, f"ARM_REG_R{rank}") for rank in range(4))
LOST = (*GIVEN, arm.ARM_REG_R12, arm.ARM_REG_LR)
NARROW = {
    arm.ARM_INS_LDRB: (1, False), arm.ARM_INS_LDRSB: (1, True), arm.ARM_INS_LDRH: (2, False), arm.ARM_INS_LDRSH: (2, True),
    arm.ARM_INS_LDR: (4, False),
}
STORED = {arm.ARM_INS_STRB: 1, arm.ARM_INS_STRH: 2, arm.ARM_INS_STR: 4}
UNFOLLOWED = frozenset((
    arm.ARM_INS_STM, arm.ARM_INS_STMDA, arm.ARM_INS_STMDB, arm.ARM_INS_STMIB, arm.ARM_INS_PUSH, arm.ARM_INS_STRD, arm.ARM_INS_STRT,
    arm.ARM_INS_STRBT, arm.ARM_INS_SWP, arm.ARM_INS_SWPB, arm.ARM_INS_SVC,
))
DEVICES = range(0x04000000, 0x05000000)
SHIFTS = {arm.ARM_INS_LSL: arm.ARM_SFT_LSL, arm.ARM_INS_LSR: arm.ARM_SFT_LSR, arm.ARM_INS_ASR: arm.ARM_SFT_ASR}
HALVED = {arm.ARM_INS_SMULBB: False, arm.ARM_INS_SMLABB: True}
MULTIPLIED = {arm.ARM_INS_MUL: False, arm.ARM_INS_MLA: True, **HALVED}
MOST_VISITS = 4


@dataclass(frozen=True)
class Cell:
    register: int
    at: int
    size: int

    def touches(self, other: Cell) -> bool:
        return self.register != other.register or self.at < other.at + other.size and other.at < self.at + self.size


type Key = int | tuple[str, int] | Cell


@dataclass(frozen=True)
class Known:
    words: tuple[Span, ...] = ()
    result: Callable[[int], Span] = lambda _: ANY
    limit: Callable[[int, int], Span | None] = lambda _address, _size: None


type State = dict[Key, Held]


def _forget(state: State, is_lost: Callable[[Cell], bool]) -> None:
    for key in [key for key in state if isinstance(key, Cell) and is_lost(key)]:
        del state[key]


def _told(state: State) -> State:
    return {key: held for key, held in state.items() if held != ANY or isinstance(key, Cell)}


def _joined(before: State, after: State, is_wide: bool) -> State:
    found: State = {}
    for key, held in before.items():
        other = after.get(key)
        if other == held:
            found[key] = held
        elif isinstance(held, Span) and isinstance(other, Span):
            both = held.joined(other)
            found[key] = held.widened().joined(other.widened()) if is_wide and both != held else both
    return _told(found)


class Flowing:
    def __init__(
        self, instructions: Mapping[int, Instruction], following: Callable[[Instruction], Iterable[int]], words: Mapping[int, int],
        entries: Mapping[int, tuple[Span, ...]], known: Known,
    ) -> None:
        self.instructions, self.following, self.words, self.known = instructions, following, words, known
        self.states: dict[int, State] = {}
        self.visits: dict[int, int] = {}
        self.has_frame = False
        for start, spans in entries.items():
            self._arrive(start, {SP: Frame(0), **dict(zip(GIVEN, spans, strict=False))})
        self.todo = sorted(self.states, reverse=True)
        while self.todo:
            self._visit(self.todo.pop())

    def _arrive(self, address: int, state: State) -> bool:
        before = self.states.get(address)
        after = _told(state) if before is None else {}
        if before is not None:
            self.visits[address] = self.visits.get(address, 0) + 1
            after = _joined(before, state, self.visits[address] > MOST_VISITS)
        self.states[address] = after
        return after != before

    def _visit(self, address: int) -> None:
        found = self.instructions.get(address)
        if found is None:
            return
        before = self.states[address]
        after = self._stepped(found, dict(before))
        if found.is_conditional:
            is_gone = found.raw.id not in CALLS and PC in found.raw.regs_access()[1]
            after = dict(before) if is_gone else _joined(before, after, False)
        self.todo += [target for target in self.following(found) if target in self.instructions and self._arrive(target, after)]

    def operand(self, state: State, raw: arm.CsInsn, operand: arm.ArmOp) -> Held:
        if operand.type == arm.ARM_OP_IMM:
            return one(signed(operand.imm & MASK))
        if operand.type != arm.ARM_OP_REG or operand.reg == PC:
            return ANY
        held, kind, by = state.get(operand.reg, ANY), operand.shift.type, operand.shift.value
        if kind == arm.ARM_SFT_INVALID or not by:
            return held
        return self.shifted(span_of(held), raw.address, operand.reg, kind, by)

    @staticmethod
    def shifted(value: Span, at: int, register: int, kind: int, by: int) -> Span:
        if kind == arm.ARM_SFT_LSL and by < BITS:
            return value.cut(Cut(at, Operand(register), BITS - by), BITS - by <= CASTS).left(by)
        if kind in (arm.ARM_SFT_LSR, arm.ARM_SFT_ASR):
            return value.right(min(by, BITS - 1), kind == arm.ARM_SFT_ASR)
        return ANY

    def _stepped(self, found: Instruction, state: State) -> State:
        raw = found.raw
        if raw.id in CALLS:
            return self._called(raw, state)
        writes, value = raw.regs_access()[1], self.value(state, raw)
        if raw.id == arm.ARM_INS_PUSH or raw.id == arm.ARM_INS_STMDB and raw.operands[0].reg == SP and raw.writeback:
            self._pushed(raw, state)
        elif raw.id in STORED:
            self._stored(raw, state)
        if raw.id in UNFOLLOWED:
            _forget(state, lambda _: True)
        moved = self._moved(raw, state)
        _forget(state, lambda cell: cell.register in writes)
        for register in writes:
            if register != SP or not isinstance(state.get(SP), Frame):
                state.pop(register, None)
        if raw.id in (arm.ARM_INS_POP, arm.ARM_INS_LDM) and SP in writes:
            state.pop(SP, None)
        first = raw.operands[0] if raw.operands else None
        if value is not None and first is not None and first.type == arm.ARM_OP_REG and first.reg in writes:
            self.has_frame = self.has_frame or isinstance(value, Frame) and first.reg != SP
            state[first.reg] = value
        return state | moved

    def _called(self, raw: arm.CsInsn, state: State) -> State:
        target = raw.operands[0].imm & ~1 if raw.operands[0].type == arm.ARM_OP_IMM else 0
        if target in self.instructions and self._arrive(target, {SP: Frame(0), **{each: span_of(state.get(each)) for each in GIVEN}}):
            self.todo.append(target)
        _forget(state, lambda _: True)
        kept = {key: held for key, held in state.items() if key not in LOST and not (self.has_frame and isinstance(key, tuple))}
        return kept | {GIVEN[0]: self.known.result(target)}

    def value(self, state: State, raw: arm.CsInsn) -> Held | None:
        operands = raw.operands
        if raw.id in NARROW:
            return self._loaded(state, raw)
        if raw.id in (arm.ARM_INS_MOV, arm.ARM_INS_MVN):
            held = self.operand(state, raw, operands[1])
            return held if raw.id == arm.ARM_INS_MOV else span_of(held).turned().plus(one(-1))
        if raw.id in SHIFTS:
            if operands[-1].type != arm.ARM_OP_IMM:
                return ANY if len(operands) == 3 else self.operand(state, raw, operands[-1])
            register = operands[-2].reg
            return self.shifted(span_of(state.get(register)), raw.address, register, SHIFTS[raw.id], operands[-1].imm)
        if raw.id in MULTIPLIED:
            return self._multiplied(state, raw)
        if raw.id == arm.ARM_INS_CLZ:
            return Span(0, BITS)
        if len(operands) < 2 or any(each.type not in (arm.ARM_OP_REG, arm.ARM_OP_IMM) for each in operands):
            return None
        return self._combined(state, raw)

    def _combined(self, state: State, raw: arm.CsInsn) -> Held:
        first, second = raw.operands[-2:]
        left, right = self.operand(state, raw, first), self.operand(state, raw, second)
        if isinstance(left, Frame) and isinstance(right, Span) and right.is_fixed and raw.id in (arm.ARM_INS_ADD, arm.ARM_INS_SUB):
            return Frame(left.offset + (right.low if raw.id == arm.ARM_INS_ADD else -right.low))
        left, right = span_of(left), span_of(right)
        if raw.id in (arm.ARM_INS_ADD, arm.ARM_INS_CMN):
            return left.plus(right)
        if raw.id in (arm.ARM_INS_SUB, arm.ARM_INS_CMP):
            return left.plus(right.turned())
        if raw.id == arm.ARM_INS_RSB:
            return right.plus(left.turned())
        if raw.id in (arm.ARM_INS_ORR, arm.ARM_INS_EOR, arm.ARM_INS_TEQ):
            return left.mixed(right)
        if raw.id in (arm.ARM_INS_AND, arm.ARM_INS_TST, arm.ARM_INS_BIC):
            return self._masked(raw, (first, left), (second, right))
        return ANY

    @staticmethod
    def _masked(raw: arm.CsInsn, first: tuple[arm.ArmOp, Span], second: tuple[arm.ArmOp, Span]) -> Span:
        if first[1].is_fixed and second[1].is_fixed:
            return one(signed(first[1].low & (~second[1].low if raw.id == arm.ARM_INS_BIC else second[1].low) & MASK))
        if first[1].is_fixed and raw.id != arm.ARM_INS_BIC:
            first, second = second, first
        (operand, value), (_, mask) = first, second
        if not mask.is_fixed:
            low = min((each for each in (value, mask) if each.low >= 0), key=lambda each: each.high, default=None)
            both = value.mixed(mask)
            return both if low is None or raw.id == arm.ARM_INS_BIC else Span(0, low.high, both.reaches)
        kept = (mask.low ^ MASK if raw.id == arm.ARM_INS_BIC else mask.low) & MASK
        if not kept or kept & SIGN:
            return Span(reaches=value.reaches) if kept else one(0)
        source = Operand(operand.reg, 0, operand.shift.type, operand.shift.value)
        return value.cut(Cut(raw.address, source, kept.bit_length())).masked(kept)

    def _multiplied(self, state: State, raw: arm.CsInsn) -> Span:
        values = [span_of(self.operand(state, raw, each)) for each in raw.operands[1:]]
        if raw.id in HALVED:
            values[:2] = [each.within(-(1 << 15), (1 << 15) - 1) for each in values[:2]]
        if len(values) < 2:
            return ANY
        found = values[0].times(values[1])
        return found.plus(values[2]) if MULTIPLIED[raw.id] and len(values) > 2 else found

    @staticmethod
    def _place(raw: arm.CsInsn) -> arm.ArmOpMem:
        return next(each.mem for each in raw.operands if each.type == arm.ARM_OP_MEM)

    def _slot(self, raw: arm.CsInsn, state: State) -> tuple[str, int] | None:
        place = self._place(raw)
        held = state.get(place.base)
        if not isinstance(held, Frame) or place.index:
            return None
        return "slot", held.offset + (0 if raw.post_index else place.disp)

    def _cell(self, raw: arm.CsInsn, state: State, size: int) -> Cell | None:
        place, ahead = self._place(raw), 0 if raw.post_index else self._place(raw).disp
        held = state.get(place.base)
        if place.index or place.base == PC or isinstance(held, Frame):
            return None
        if held is None or not held.is_fixed:
            return Cell(place.base, ahead, size)
        address = held.low + ahead & MASK
        return None if address in DEVICES else Cell(arm.ARM_REG_INVALID, address, size)

    def _kept(self, raw: arm.CsInsn, state: State, size: int) -> Span | None:
        cell = self._cell(raw, state, size)
        wider = (replace(cell, size=each) for each in STORED.values() if each >= size) if cell is not None else ()
        return next((span_of(state[each]) for each in wider if each in state), None)

    def _loaded(self, state: State, raw: arm.CsInsn) -> Span:
        size, is_signed = NARROW[raw.id]
        width, place, slot = 8 * size, self._place(raw), self._slot(raw, state)
        if place.base == PC and not place.index and size == 4:
            at = (raw.address + 4 * len(raw.bytes) // 2 & ~3) + place.disp
            return one(signed(self.words[at])) if at in self.words else ANY
        low, high = (-(1 << width - 1), (1 << width - 1) - 1) if is_signed else (0, (1 << width) - 1)
        kept = span_of(state.get(slot)) if slot is not None else self._kept(raw, state, size)
        if size == 4:
            return span_of(kept)
        shift = next(each.shift for each in raw.operands if each.type == arm.ARM_OP_MEM)
        source = Place(place.base, place.index or None, shift.value if shift.type == arm.ARM_SFT_LSL else 0, 0 if raw.post_index else place.disp)
        lent = ANY.cut(Cut(raw.address, source, width, True)).within(low, high)
        if kept is None:
            base = span_of(state.get(place.base))
            limit = self.known.limit(base.low + place.disp & MASK, size) if base.is_fixed and not place.index and not is_signed else None
            return lent if limit is None else lent.within(limit.low, limit.high)
        is_cut = any(each.cut.width + each.shift <= width for each in kept.reaches)
        found = (kept if is_cut else kept.cut(Cut(raw.address, source, width))).within(low, high)
        return found if slot is not None else spanning(found.low, found.high, found.reaches | lent.reaches)

    def _stored(self, raw: arm.CsInsn, state: State) -> None:
        size, register = STORED[raw.id], raw.operands[0].reg
        slot, cell = self._slot(raw, state), self._cell(raw, state, size)
        _forget(state, lambda each: cell is None or each.touches(cell))
        if slot is None and cell is None:
            return
        width, held = 8 * size, span_of(state.get(register))
        for by in range(-3, size) if slot is not None else ():
            state.pop(("slot", slot[1] + by), None)
        state[slot if cell is None else cell] = held if width == BITS else held.cut(Cut(raw.address, Operand(register), width))

    @staticmethod
    def _pushed(raw: arm.CsInsn, state: State) -> None:
        held, registers = state.get(SP), [each.reg for each in raw.operands if each.type == arm.ARM_OP_REG]
        if not isinstance(held, Frame):
            return
        registers = registers[1:] if raw.id == arm.ARM_INS_STMDB else registers
        state[SP] = Frame(held.offset - 4 * len(registers))
        for rank, register in enumerate(registers):
            state["slot", state[SP].offset + 4 * rank] = span_of(state.get(register))

    def _moved(self, raw: arm.CsInsn, state: State) -> State:
        if not raw.writeback or not any(each.type == arm.ARM_OP_MEM for each in raw.operands):
            return {}
        place = self._place(raw)
        held, by = state.get(place.base), raw.operands[-1].imm if raw.post_index else place.disp
        return {place.base: Frame(held.offset + by)} if isinstance(held, Frame) and not place.index else {}
