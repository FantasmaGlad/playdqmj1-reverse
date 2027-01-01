from __future__ import annotations

from capstone import arm
from unicorn import UC_HOOK_CODE, Uc
from unicorn import arm_const as names

from bench.decode import CALLS, Instruction
from bench.early import ACCUMULATING
from bench.flags import holds
from bench.formats import asked_at
from bench.layout import REGISTERS
from bench.machine import Processor
from bench.subject import Subject
from bench.watch import REGISTER

ARGUMENTS = tuple(getattr(arm, f"ARM_REG_R{rank}") for rank in range(REGISTERS))
CARRIED = tuple(getattr(arm, f"ARM_REG_R{rank}") for rank in range(REGISTERS, 13))
LOST = frozenset((*ARGUMENTS, arm.ARM_REG_R12, arm.ARM_REG_LR))
SAVING = frozenset((arm.ARM_INS_PUSH, arm.ARM_INS_STMDB, arm.ARM_INS_STR))


class Received:
    def __init__(self, subject: Subject) -> None:
        self.subject, self.function = subject, subject.function
        self.found: set[int] = set()
        self.written: set[int] = set()
        self.moves = {address: self._moves(each) for address, each in subject.code.instructions.items()}
        self.followed: Processor | None = None

    @staticmethod
    def _moves(found: Instruction) -> tuple[frozenset[int], frozenset[int]]:
        raw = found.raw
        reads, writes = raw.regs_access()
        kept = set(reads)
        if raw.id in ACCUMULATING:
            kept |= {operand.reg for operand in raw.operands[:2]}
        stack = arm.ARM_REG_SP
        bases = {operand.mem.base for operand in raw.operands if operand.type == arm.ARM_OP_MEM}
        if raw.id == arm.ARM_INS_PUSH or raw.id in SAVING and raw.writeback and (stack in bases or raw.operands[0].reg == stack):
            kept = set()
        elif stack in bases or raw.id == arm.ARM_INS_STM and raw.operands[0].reg == stack:
            kept -= set(CARRIED) if not writes or raw.id == arm.ARM_INS_STM else set()
        return frozenset(kept), frozenset(writes)

    def begin(self) -> None:
        self.written = set()
        self.subject.refresh()
        if self.subject.original is not self.followed:
            self.followed = self.subject.original
            self.followed.hook(UC_HOOK_CODE, self._on, self.function.address, self.function.end - 1)

    def _on(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        found = self.subject.code.instructions[address]
        if found.is_conditional and not holds(found.condition, uc.reg_read(names.UC_ARM_REG_CPSR)):
            return
        reads, writes = self.moves[address]
        self._read(reads)
        aim = self._aim(uc, found)
        if aim is not None:
            layout = self.subject.layout_of(aim)
            asked = asked_at(self.subject.original, layout)
            more = len(asked.words) if asked.is_constant else 0
            words = self.subject.pointed.words.get(address + found.size, {}).get(aim, len(layout.words))
            self._read(frozenset(ARGUMENTS[: min(REGISTERS, words + more)]))
            self.written |= LOST
        self.written |= writes

    def _read(self, registers: frozenset[int]) -> None:
        self.found |= {each for each in registers if each not in self.written and (each in ARGUMENTS or each in CARRIED)}

    def _aim(self, uc: Uc, found: Instruction) -> int | None:
        raw = found.raw
        if raw.id not in (*CALLS, arm.ARM_INS_B, arm.ARM_INS_BX):
            return None
        operand = raw.operands[0]
        if operand.type == arm.ARM_OP_IMM:
            aim = operand.imm & ~1
        elif operand.reg == arm.ARM_REG_LR:
            return None
        else:
            aim = uc.reg_read(REGISTER[operand.reg]) & ~1
        is_inside = self.function.address <= aim < self.function.end
        return None if is_inside and raw.id not in CALLS else aim

    def undeclared(self) -> set[str]:
        declared = set(ARGUMENTS[: len(self.subject.layout.words)])
        return {f"r{self._rank(each)}" for each in self.found - declared} - self.subject.unset.places

    @staticmethod
    def _rank(register: int) -> int:
        return (*ARGUMENTS, *CARRIED).index(register)
