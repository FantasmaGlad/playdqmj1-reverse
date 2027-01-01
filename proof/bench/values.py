from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import replace

from capstone import arm

from bench.decode import CALLS, MULTIPLE, PC, Instruction, read_in
from bench.flags import MASK, operand_of, shifted, signed
from bench.held import Fixed, Guard, Held, Inside, Linear, Stacked, Table, Under, Value, folded, plain
from bench.pairs import wides_given
from bench.program import OURS
from bench.turns import BITWISE, BY_REGISTER, KINDS, Test, Turned, Turns

REGISTERS = tuple(getattr(arm, f"ARM_REG_R{rank}") for rank in range(13)) + (arm.ARM_REG_SP, arm.ARM_REG_LR)
LOST = (*REGISTERS[:4], arm.ARM_REG_R12, arm.ARM_REG_LR)
LOADS = {
    arm.ARM_INS_LDRB: 1, arm.ARM_INS_LDRSB: 1, arm.ARM_INS_LDRH: 2, arm.ARM_INS_LDRSH: 2, arm.ARM_INS_LDR: 4, arm.ARM_INS_LDRD: 8,
}
TESTS = frozenset((arm.ARM_INS_CMP, arm.ARM_INS_CMN, arm.ARM_INS_TEQ, arm.ARM_INS_TST))
UNDER = frozenset((arm.ARM_CC_LS, arm.ARM_CC_LO, arm.ARM_CC_EQ)), frozenset((arm.ARM_CC_HI, arm.ARM_CC_HS, arm.ARM_CC_NE))
BELOW = frozenset((arm.ARM_CC_LO,)), frozenset((arm.ARM_CC_HS,))
LEAVING = frozenset((arm.ARM_INS_POP, arm.ARM_INS_LDM, arm.ARM_INS_BX, arm.ARM_INS_B, *CALLS))
SP = arm.ARM_REG_SP
MOVED = (*MULTIPLE, arm.ARM_INS_LDM)
MOST_ENTRIES = 1024
FIRST_NEW = 128


class Values:
    def __init__(
        self, instructions: Mapping[int, Instruction], words: Mapping[int, int], relocated: frozenset[int], end: int,
        objects: Iterable[tuple[int, int, str]], starts: Iterable[int],
    ) -> None:
        self.instructions, self.words, self.relocated, self.objects = instructions, words, relocated, tuple(objects)
        self.end, self.starts = end, frozenset(starts)
        self._entries: dict[int, Held] = {
            start: {register: Linear(start << 8 | register) for register in REGISTERS} | {SP: Stacked()} for start in self.starts
        }
        self.turns, is_settled = Turns(), False
        while not is_settled:
            self._begin()
            among = dict(self.turns.among)
            is_settled = all([self._visit(instructions[address]) for address in sorted(instructions)])
            is_settled = is_settled and not self._is_entered and among == self.turns.among
        self.guards = {address: tuple(self._guards(address)) for address in self.tables}
        for address, table in self.tables.items():
            told = max((guard.count for guard in self.guards[address]), default=0)
            self.tables[address] = replace(table, count=min(self.ends[address] or told, MOST_ENTRIES + 1))

    def _begin(self) -> None:
        self.constants: set[int] = set()
        self.wides: set[int] = set()
        self.tables: dict[int, Table] = {}
        self.ends: dict[int, int] = {}
        self.jumps: dict[int, tuple[int, int]] = {}
        self.puzzles: set[int] = set()
        self.stacked: set[int] = set()
        self.unsure: set[int] = set()
        self._is_entered = self.has_frame = False
        self.turns.clear()
        self._indexes: dict[int, Linear] = {}
        self._loaded: dict[int, int] = {}

    def _visit(self, found: Instruction) -> bool:
        if found.address not in self._entries:
            return True
        self._held, self._at, self._names = dict(self._entries[found.address]), found.address, FIRST_NEW
        self._condition = found.condition
        self._step(found)
        if found.raw.update_flags or found.raw.id in CALLS:
            self._held = {register: plain(value) for register, value in self._held.items()}
        return all([self._arrive(target) or target > found.address for target in self.following(found)])

    def _arrive(self, address: int) -> bool:
        before = self._entries.get(address)
        if address in self.starts or address not in self.instructions:
            return True
        after = dict(self._held) if before is None else {
            register: self._joined(value, self._held[register], Linear(address << 8 | register)) for register, value in before.items()
        }
        self._entries[address] = after
        return after == before

    def _joined(self, first: Value | Under, second: Value | Under, otherwise: Value) -> Value | Under:
        if first == second:
            return first
        first, second = plain(first), plain(second)
        stacked = [each for each in (first, second) if isinstance(each, Stacked)]
        if stacked:
            return Stacked(any(each.is_indexed for each in stacked))
        return first if first == second else self.turns.joined(first, second, otherwise)

    def following(self, found: Instruction) -> Iterator[int]:
        raw = found.raw
        if raw.id == arm.ARM_INS_B:
            yield raw.operands[0].imm
        elif found.address in self.jumps:
            yield from self.targets(found.address)
        leaves = raw.id in (arm.ARM_INS_B, arm.ARM_INS_BX) or raw.id not in CALLS and PC in raw.regs_access()[1]
        if found.is_conditional or not leaves:
            yield found.address + found.size

    def targets(self, jump: int, without: frozenset[int] = frozenset()) -> set[int]:
        load, shift = self.jumps[jump]
        table, found = self.tables[load], set()
        for rank in range(table.count):
            held = self.words[table.first + rank * table.stride] & (1 << 8 * table.size) - 1
            if rank not in without:
                found.add(held & ~1 if load == jump else jump + 8 + (held << shift))
        return found

    def _guards(self, address: int) -> Iterator[Guard]:
        index, end = self._indexes[address], self.ends[address]
        for test, limit in self.turns.tests.get(index.origin, {}).items() if index.sign > 0 else ():
            for is_strict, sides in ((False, UNDER), (True, BELOW)):
                count = index.given(limit.highest(is_strict)) + 1
                if 0 < count < (end or MOST_ENTRIES + 1):
                    yield Guard(test, count, *sides)

    def ending(self) -> set[int]:
        return {
            test for address, table in self.tables.items() for test, limit in self.turns.tests.get(self._indexes[address].origin, {}).items()
            if self._indexes[address].given(limit.left.root(limit.value)) == table.count - 1
        }

    def settle(self, counts: Mapping[int, int]) -> None:
        for address, count in counts.items():
            if 0 < count <= MOST_ENTRIES:
                self.tables[address] = replace(self.tables[address], count=count)
                self.constants |= {self._indexes[address].root(rank) for rank in range(-1, count + 1)}
                continue
            del self.tables[address]
            lost = {jump for jump, (load, _) in self.jumps.items() if load == address}
            self.puzzles |= {address, *lost}
            self.jumps = {jump: held for jump, held in self.jumps.items() if jump not in lost}

    def _new(self) -> Linear:
        self._names += 1
        return Linear(self._at << 8 | self._names - 1)

    def _of(self, register: int) -> Value:
        held = self._held.get(register) or self._new()
        return held.value if isinstance(held, Under) and held.condition == self._condition else plain(held)

    def _tell(self, value: int) -> None:
        self.constants |= {signed(each & MASK) for each in (value - 1, value, value + 1)}

    def _operand(self, operand: arm.ArmOp) -> Value:
        if operand.type == arm.ARM_OP_IMM:
            return Fixed(operand.imm & MASK)
        if operand.type != arm.ARM_OP_REG or operand.reg == PC:
            return self._new()
        if operand.shift.type > arm.ARM_SFT_RRX:
            return self._turned(operand.reg, operand.shift.type - BY_REGISTER, operand.shift.value)
        return self._shifted(self._of(operand.reg), operand.shift.type, operand.shift.value)

    def _shifted(self, value: Value, kind: int, by: int) -> Value:
        if kind == arm.ARM_SFT_INVALID or not by:
            return value
        if isinstance(value, Fixed):
            return Fixed(shifted(value.value, kind, by), value.is_place)
        if isinstance(value, Turned):
            self.turns.cut(value, kind, by)
        if isinstance(value, Linear) and value.shift < 0 and kind == arm.ARM_SFT_LSL:
            return Inside(0, value, by)
        if isinstance(value, Linear) and kind in (arm.ARM_SFT_LSL, arm.ARM_SFT_LSR, arm.ARM_SFT_ASR):
            return replace(value, shift=value.shift + (by if kind == arm.ARM_SFT_LSL else -by))
        return self._new()

    def _turned(self, register: int, kind: int, by: int) -> Value:
        return self.turns.turned(self._at, self._of(register), kind, by, self._of(by), self._loaded) or self._new()

    def _enter(self, raw: arm.CsInsn) -> None:
        target = raw.operands[0].imm & ~1 if raw.operands[0].type == arm.ARM_OP_IMM else 0
        for register in REGISTERS[:4] if target in self.starts else ():
            held, before = self._of(register), self._entries[target][register]
            if isinstance(held, Stacked) and before not in (held, Stacked(True)):
                self._entries[target][register], self._is_entered = held, True

    def _step(self, found: Instruction) -> None:
        raw = found.raw
        for register in read_in(raw) if raw.id not in BITWISE else ():
            self.turns.look(plain(self._held[register]) if register in self._held else None)
        if raw.id in CALLS:
            self.wides |= wides_given(raw, self._of)
            self._enter(raw)
            for register in LOST:
                self._held[register] = self._new()
            return
        if raw.id in TESTS:
            self._test(found)
            return
        if any(each.shift.type > arm.ARM_SFT_RRX for each in raw.operands) or raw.id in KINDS and raw.operands[-1].type == arm.ARM_OP_REG:
            self.constants |= set(range(33))
        if raw.id == arm.ARM_INS_CLZ or raw.update_flags and raw.id in (arm.ARM_INS_SUB, arm.ARM_INS_RSB):
            self._note_nought(raw)
        if self._is_on_stack(raw):
            self.stacked.add(found.address)
        writes = raw.regs_access()[1]
        value = self._loading(found) if raw.id in LOADS else self._computed(raw)
        if raw.update_flags:
            self.turns.signs(value, raw.address)
        if raw.id in (arm.ARM_INS_AND, arm.ARM_INS_BIC):
            self._note_mask(raw, value)
        if PC in writes and raw.id not in LEAVING:
            self._jump(found, value)
            return
        before, kept = dict(self._held), self._bases(raw)
        for register in writes:
            if register in REGISTERS and not (register in kept and isinstance(plain(before[register]), Stacked)):
                self._held[register] = self._new()
        first = raw.operands[0] if raw.operands else None
        if value is not None and first is not None and first.type == arm.ARM_OP_REG and first.reg in writes and first.reg in REGISTERS:
            otherwise = self._joined(plain(before[first.reg]), value, self._new())
            self.has_frame = self.has_frame or isinstance(value, Stacked) and first.reg != SP
            self._held[first.reg] = Under(found.condition, value, otherwise) if found.is_conditional else value

    @staticmethod
    def _bases(raw: arm.CsInsn) -> set[int]:
        found = {SP} | {each.mem.base for each in raw.operands if each.type == arm.ARM_OP_MEM}
        return found | {raw.operands[0].reg} if raw.id in MOVED else found

    def _is_on_stack(self, raw: arm.CsInsn) -> bool:
        if raw.id in MOVED:
            return self._of(raw.operands[0].reg) == Stacked(True)
        for place in (each.mem for each in raw.operands if each.type == arm.ARM_OP_MEM):
            held = [self._of(register) for register in (place.base, place.index) if register in REGISTERS]
            if place.base != PC and not any(isinstance(each, Stacked) for each in held):
                self.unsure.add(raw.address)
            moves = [each for each in held if not isinstance(each, (Fixed, Stacked))]
            if any(isinstance(each, Stacked) and (each.is_indexed or moves) for each in held):
                return True
        return False

    def _note_nought(self, raw: arm.CsInsn) -> None:
        left, right = self._operand(raw.operands[1]), Fixed(0) if raw.id == arm.ARM_INS_CLZ else self._operand(raw.operands[-1])
        if isinstance(left, Linear) and isinstance(right, Fixed) and not right.is_place:
            self.turns.compare(raw.address, left, right.value)

    def _note_mask(self, raw: arm.CsInsn, value: Value | None) -> None:
        first, second = raw.operands[-2:]
        left, right = self._operand(first), self._operand(second)
        if raw.id != arm.ARM_INS_BIC and isinstance(left, Fixed):
            first, left, right = second, right, left
        if isinstance(right, Fixed) and not right.is_place and not isinstance(left, Fixed):
            self.turns.pick(raw.address, operand_of(first), right.value ^ MASK * (raw.id == arm.ARM_INS_BIC), left, value)

    def _test(self, found: Instruction) -> None:
        left, right = (self._operand(each) for each in found.raw.operands[:2])
        if found.raw.id == arm.ARM_INS_TST:
            self._note_mask(found.raw, None)
        if isinstance(left, Turned) or isinstance(right, Turned):
            self.turns.combined(arm.ARM_INS_AND if found.raw.id == arm.ARM_INS_TST else arm.ARM_INS_SUB, left, right)
        if isinstance(left, Fixed):
            left, right = right, left
        if not isinstance(right, Fixed) or right.is_place:
            return
        value = -right.value & MASK if found.raw.id == arm.ARM_INS_CMN else right.value
        self._tell(value)
        if isinstance(left, Linear):
            self._tell(left.root(value))
            self._tell(left.root(value + 1))
            self._bound(found, left, value)

    def _bound(self, found: Instruction, left: Linear, value: int) -> None:
        self.turns.compare(found.address, left, value)
        if left.sign > 0 and found.raw.id == arm.ARM_INS_CMP:
            self.turns.tests.setdefault(left.origin, {})[found.address] = Test(left, value)

    def _computed(self, raw: arm.CsInsn) -> Value | None:
        operands = raw.operands
        if raw.id in (arm.ARM_INS_MOV, arm.ARM_INS_MVN) and len(operands) == 2:
            value = self._operand(operands[1])
            if raw.id == arm.ARM_INS_MOV:
                return value
            return Fixed(value.value ^ MASK) if isinstance(value, Fixed) else value if isinstance(value, Turned) else self._new()
        if raw.id in KINDS:
            if (last := operands[-1]).type != arm.ARM_OP_IMM:
                return self._turned(operands[1].reg, KINDS[raw.id], last.reg) if len(operands) == 3 else self._operand(last)
            return self._shifted(self._of(operands[-2].reg), KINDS[raw.id], last.imm)
        if len(operands) != 3 or any(each.type not in (arm.ARM_OP_REG, arm.ARM_OP_IMM) for each in operands):
            return None
        return self._combined(raw.id, self._operand(operands[1]), self._operand(operands[2]))

    def _combined(self, kind: int, left: Value, right: Value) -> Value:
        if isinstance(left, Turned) or isinstance(right, Turned):
            return self.turns.combined(kind, left, right) or self._new()
        if kind == arm.ARM_INS_RSB:
            kind, left, right = arm.ARM_INS_SUB, right, left
        if isinstance(left, Stacked) != isinstance(right, Stacked) and kind in (arm.ARM_INS_ADD, arm.ARM_INS_SUB):
            place, by = (left, right) if isinstance(left, Stacked) else (right, left)
            return Stacked(place.is_indexed or not isinstance(by, Fixed))
        if isinstance(left, Fixed) and isinstance(right, Fixed):
            return self._folded(kind, left, right)
        if kind in (arm.ARM_INS_ADD, arm.ARM_INS_ORR, arm.ARM_INS_EOR, arm.ARM_INS_AND) and isinstance(left, Fixed):
            left, right = right, left
        if kind == arm.ARM_INS_ADD and isinstance(right, Fixed) and isinstance(left, Linear) and OURS <= right.value < self.end:
            return Inside(right.value, replace(left, shift=min(left.shift, 0)), max(left.shift, 0))
        if isinstance(left, Fixed) and isinstance(right, Linear) and kind == arm.ARM_INS_SUB:
            turned = replace(right, sign=-right.sign, add=-right.add) if right.shift == 0 else None
            return self._moved(turned, signed(left.value))
        if isinstance(left, Linear) and isinstance(right, Fixed):
            if kind == arm.ARM_INS_AND:
                return self._masked(left, right.value)
            if kind in (arm.ARM_INS_ADD, arm.ARM_INS_SUB, arm.ARM_INS_EOR):
                return self._moved(left, signed(right.value) if kind == arm.ARM_INS_ADD else -signed(right.value))
        if isinstance(left, Inside) and isinstance(right, Fixed) and kind == arm.ARM_INS_ADD and (left.base or OURS <= right.value < self.end):
            return replace(left, base=left.base + signed(right.value))
        return self._new()

    def _moved(self, value: Linear | None, by: int) -> Value:
        found = None if value is None else value.moved(by)
        if found is None:
            return self._new()
        self._tell(found.root(0))
        return found

    def _masked(self, value: Linear, mask: int) -> Linear:
        found = replace(value, origin=self._new().origin)
        if value.sign > 0:
            self.turns.tops[found.origin] = Test(found, mask)
        return found

    def _folded(self, kind: int, left: Fixed, right: Fixed) -> Value:
        result = folded(kind, left.value, right.value)
        if result is None:
            return self._new()
        is_place = left.is_place or right.is_place
        if not is_place:
            self._tell(result)
        return Fixed(result & MASK, is_place)

    def _loading(self, found: Instruction) -> Value:
        raw, value = found.raw, self._new()
        place = next(each for each in raw.operands if each.type == arm.ARM_OP_MEM)
        base, index = place.mem.base, place.mem.index
        if base == PC and not index:
            at = (found.address + (4 if found.size == 2 else 8) & ~3) + place.mem.disp
            if at not in self.words:
                return value
            if at not in self.relocated:
                self._tell(self.words[at])
            return Fixed(self.words[at], at in self.relocated)
        aimed = self._aimed(found, place)
        if aimed is None:
            return value
        self._note_table(found.address, aimed, LOADS[raw.id])
        self._loaded[value.origin] = found.address
        return value

    def _aimed(self, found: Instruction, place: arm.ArmOp) -> Inside | None:
        base, index = place.mem.base, place.mem.index
        if base == PC:
            ranks = self._of(index)
            is_table = isinstance(ranks, Linear) and place.shift.type == arm.ARM_SFT_LSL
            return Inside(found.address + 8, ranks, place.shift.value) if is_table else None
        held = self._of(base)
        if not index:
            return replace(held, base=held.base + place.mem.disp) if isinstance(held, Inside) else None
        other = self._shifted(self._of(index), place.shift.type, place.shift.value)
        joined = self._combined(arm.ARM_INS_ADD, held, other)
        return joined if isinstance(joined, Inside) else None

    def _note_table(self, address: int, aimed: Inside, size: int) -> None:
        stride, index = 1 << aimed.scale, aimed.index
        ends = (end for start, end, _ in self.objects if start <= aimed.base < end)
        held = -((aimed.base - next(ends, aimed.base)) // stride) or self._run(aimed.base, stride)
        top = self.turns.tops.get(index.origin) if index.sign > 0 else None
        masked = 0 if top is None else index.given(top.highest(False)) + 1
        self._indexes[address] = index
        self.ends[address] = min((each for each in (held, masked) if each > 0), default=0)
        told = max((guard.count for guard in self._guards(address)), default=0)
        self.tables[address] = Table(aimed.base, stride, size, min(self.ends[address] or told, MOST_ENTRIES + 1))

    def _run(self, base: int, stride: int) -> int:
        at = base
        while stride == 4 and at in self.relocated and self.words[at] & ~1 in self.instructions:
            at += stride
        return (at - base) // stride

    def _jump(self, found: Instruction, value: Value | None) -> None:
        raw = found.raw
        if raw.id == arm.ARM_INS_LDR:
            place = raw.operands[-1]
            if found.address in self.tables:
                self.jumps[found.address] = found.address, 0
            elif place.mem.index:
                self.puzzles.add(found.address)
            return
        last = raw.operands[-1]
        held = self._of(last.reg) if last.type == arm.ARM_OP_REG and last.reg in REGISTERS else None
        load = self._loaded.get(held.origin) if isinstance(held, Linear) else None
        is_known = raw.id == arm.ARM_INS_ADD and raw.operands[1].reg == PC and last.shift.type in (arm.ARM_SFT_INVALID, arm.ARM_SFT_LSL)
        if load is None or not is_known:
            self.puzzles.add(found.address)
        else:
            self.jumps[found.address] = load, last.shift.value

