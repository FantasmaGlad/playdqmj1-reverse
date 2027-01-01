from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field

import capstone
from capstone import arm

from bench.errors import Refused
from bench.gamemap import Function, Jump

ALWAYS = frozenset((arm.ARM_CC_AL, arm.ARM_CC_INVALID))
CALLS = frozenset((arm.ARM_INS_BL, arm.ARM_INS_BLX))
STORES = frozenset(
    (
        arm.ARM_INS_STR, arm.ARM_INS_STRB, arm.ARM_INS_STRH, arm.ARM_INS_STRD, arm.ARM_INS_STM, arm.ARM_INS_STMDB,
        arm.ARM_INS_STMIB, arm.ARM_INS_STMDA, arm.ARM_INS_SWP, arm.ARM_INS_SWPB,
    )
)
MULTIPLE = frozenset((arm.ARM_INS_STM, arm.ARM_INS_STMDB, arm.ARM_INS_STMIB, arm.ARM_INS_STMDA))
STRANGE = frozenset(
    (
        arm.ARM_INS_MSR, arm.ARM_INS_MCR, arm.ARM_INS_MRC, arm.ARM_INS_SVC, arm.ARM_INS_CPS, arm.ARM_INS_MCRR,
        arm.ARM_INS_MRRC, arm.ARM_INS_CDP, arm.ARM_INS_LDC, arm.ARM_INS_STC, arm.ARM_INS_BKPT,
    )
)
UNREADABLE = 0
STACK_REGISTERS = frozenset((arm.ARM_REG_SP,))
PC, LR = arm.ARM_REG_PC, arm.ARM_REG_LR

TAKEN, PASSED, EQUAL = "taken", "passed", "equal"
SIDES = {True: TAKEN, False: PASSED}


def read_in(raw: capstone.CsInsn) -> set[int]:
    shifts = (each.shift for each in raw.operands if each.type == arm.ARM_OP_REG)
    return {*raw.regs_access()[0], *(each.value for each in shifts if each.type > arm.ARM_SFT_RRX)}


type Edge = tuple[int, bool | None]
type Impossible = tuple[int, str]


@dataclass
class Instruction:
    address: int
    size: int
    condition: int
    raw: capstone.CsInsn
    edges: list[Edge] = field(default_factory=list)

    @property
    def is_conditional(self) -> bool:
        return self.condition not in ALWAYS


def strangers_in(content: bytes, start: int, is_thumb: bool) -> set[int]:
    reader = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB if is_thumb else capstone.CS_MODE_ARM)
    reader.skipdata = True
    return {found.address for found in reader.disasm(content, start) if found.id == UNREADABLE or found.id in STRANGE}


class Words:
    def __init__(self, content: bytes, start: int) -> None:
        self.content, self.start = content, start

    def __contains__(self, address: object) -> bool:
        return isinstance(address, int) and self.start <= address <= self.start + len(self.content) - 4

    def __getitem__(self, address: int) -> int:
        return int.from_bytes(self.content[address - self.start : address - self.start + 4], "little")


class Code:
    def __init__(self, function: Function, content: bytes) -> None:
        self.function = function
        self.instructions: dict[int, Instruction] = {}
        self.literals: dict[int, int] = {}
        self.jumps: dict[int, Jump] = {jump.address: jump for jump in function.flow.jumps}
        self._content = content
        mode = capstone.CS_MODE_THUMB if function.is_thumb else capstone.CS_MODE_ARM
        self._reader = capstone.Cs(capstone.CS_ARCH_ARM, mode)
        self._reader.detail = True
        self._walk()
        self._agree()

    def word(self, address: int, size: int = 4) -> int:
        at = address - self.function.address
        return int.from_bytes(self._content[at : at + size], "little")

    def words(self) -> Words:
        return Words(self._content, self.function.address)

    def starts(self) -> set[int]:
        jumps = (self.instructions[address] for address in self.jumps.keys() & self.instructions.keys())
        return {self.function.address, *(target for found in jumps for target, _ in found.edges)}

    def _inside(self, address: int) -> bool:
        return self.function.address <= address < self.function.end

    def _read(self, address: int) -> Instruction:
        at = address - self.function.address
        raw = next(self._reader.disasm(self._content[at : at + 4], address, 1), None)
        if raw is None:
            raise Refused(self.function.module, 0, f"{address:#010x} is not an instruction")
        return Instruction(address, raw.size, raw.cc, raw)

    def _walk(self) -> None:
        todo = [self.function.address]
        while todo:
            address = todo.pop()
            if address in self.instructions or not self._inside(address):
                continue
            found = self._read(address)
            self.instructions[address] = found
            self._note_literal(found)
            found.edges = [edge for edge in self._leaves(found) if self._inside(edge[0])]
            todo.extend(target for target, _ in found.edges)

    def _note_literal(self, found: Instruction) -> None:
        for operand in found.raw.operands:
            if operand.type == arm.ARM_OP_MEM and operand.mem.base == PC and operand.mem.index == 0:
                ahead = 4 if self.function.is_thumb else 8
                at = (found.address + ahead & ~3) + operand.mem.disp
                if self._inside(at):
                    self.literals[at] = self.word(at)

    def _leaves(self, found: Instruction) -> Iterator[Edge]:
        raw, following = found.raw, found.address + found.size
        jump = self.jumps.get(found.address)
        if jump is not None:
            step = 4 if not self.function.is_thumb else 2
            yield from ((jump.first + step * rank, True) for rank in range(jump.cases))
            yield following, False
            return
        if raw.id == arm.ARM_INS_B:
            yield raw.operands[0].imm, True if found.is_conditional else None
            if found.is_conditional:
                yield following, False
            return
        if raw.id in CALLS or not self._leaves_for_good(found):
            yield following, None
        elif found.is_conditional:
            yield following, False

    def _leaves_for_good(self, found: Instruction) -> bool:
        if found.raw.id == arm.ARM_INS_BX:
            before = self.instructions.get(found.address - found.size)
            return before is None or not (before.raw.id == arm.ARM_INS_MOV and LR in before.raw.regs_access()[1])
        return PC in found.raw.regs_access()[1]

    def _agree(self) -> None:
        step = 2 if self.function.is_thumb else 4
        known = set(self.literals)
        for found in self.instructions.values():
            known.update(range(found.address, found.address + found.size, step))
        for literal in self.literals:
            known.update(range(literal, literal + 4, step))
        for start, size in self.function.flow.unreached:
            known.update(range(start, start + size, step))
        lost = [address for address in range(self.function.address, self.function.end, step) if address not in known]
        if lost:
            raise Refused(self.function.module, 0, f"{lost[0]:#010x} is not explained by flow.json")

    def reachable(self, infeasible: frozenset[Impossible]) -> set[int]:
        found: set[int] = set()
        todo = [self.function.address]
        while todo:
            address = todo.pop()
            if address in found or address not in self.instructions or (address, TAKEN) in infeasible and self._is_case(address):
                continue
            found.add(address)
            todo.extend(target for target, outcome in self.instructions[address].edges if (address, SIDES.get(outcome)) not in infeasible)
        return found

    def _is_case(self, address: int) -> bool:
        return any(jump.first <= address < jump.first + 4 * jump.cases for jump in self.jumps.values())

    def stores(self) -> dict[int, int]:
        kept = (found for found in self.instructions.values() if found.raw.id in STORES and not self._on_stack(found))
        return {found.address: self._words(found) for found in kept}

    def strangers(self) -> set[int]:
        return {address for address, found in self.instructions.items() if found.raw.id in STRANGE}

    @staticmethod
    def _words(found: Instruction) -> int:
        if found.raw.id == arm.ARM_INS_STRD:
            return 2
        return len(found.raw.operands) - 1 if found.raw.id in MULTIPLE else 1

    @staticmethod
    def _on_stack(found: Instruction) -> bool:
        operands = found.raw.operands
        bases = [operand.mem.base for operand in operands if operand.type == arm.ARM_OP_MEM]
        if not bases and operands and operands[0].type == arm.ARM_OP_REG:
            bases = [operands[0].reg]
        return any(base in STACK_REGISTERS for base in bases)
