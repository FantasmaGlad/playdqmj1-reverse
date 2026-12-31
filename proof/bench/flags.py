from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from capstone import arm

from bench.decode import EQUAL, SIDES, Code, Impossible, Instruction

MASK = (1 << 32) - 1
NEGATIVE, ZERO, CARRY, OVERFLOW = 1 << 31, 1 << 30, 1 << 29, 1 << 28
COMPARED = {arm.ARM_INS_CMP, arm.ARM_INS_SUB}
DIFFERENCES = COMPARED | {arm.ARM_INS_RSB, arm.ARM_INS_SBC, arm.ARM_INS_RSC}
SUMS = {arm.ARM_INS_CMN, arm.ARM_INS_ADD, arm.ARM_INS_ADC}
CHAINED = {arm.ARM_INS_SBC, arm.ARM_INS_RSC, arm.ARM_INS_ADC}
REVERSED = {arm.ARM_INS_RSB, arm.ARM_INS_RSC}
HOLDS: dict[int, Callable[[int], bool]] = {
    arm.ARM_CC_EQ: lambda flags: bool(flags & ZERO),
    arm.ARM_CC_HS: lambda flags: bool(flags & CARRY),
    arm.ARM_CC_MI: lambda flags: bool(flags & NEGATIVE),
    arm.ARM_CC_VS: lambda flags: bool(flags & OVERFLOW),
    arm.ARM_CC_HI: lambda flags: bool(flags & CARRY) and not flags & ZERO,
    arm.ARM_CC_GE: lambda flags: bool(flags & NEGATIVE) == bool(flags & OVERFLOW),
    arm.ARM_CC_GT: lambda flags: not flags & ZERO and bool(flags & NEGATIVE) == bool(flags & OVERFLOW),
}
OPPOSITE = {
    arm.ARM_CC_NE: arm.ARM_CC_EQ, arm.ARM_CC_LO: arm.ARM_CC_HS, arm.ARM_CC_PL: arm.ARM_CC_MI, arm.ARM_CC_VC: arm.ARM_CC_VS,
    arm.ARM_CC_LS: arm.ARM_CC_HI, arm.ARM_CC_LT: arm.ARM_CC_GE, arm.ARM_CC_LE: arm.ARM_CC_GT,
}
CARRY_ONLY = frozenset((arm.ARM_CC_HS, arm.ARM_CC_LO, arm.ARM_CC_VS, arm.ARM_CC_VC))
WHEN_EQUAL = ZERO | CARRY


def holds(condition: int, flags: int) -> bool:
    if condition in OPPOSITE:
        return not HOLDS[OPPOSITE[condition]](flags)
    return HOLDS[condition](flags)


@dataclass(frozen=True)
class Operand:
    register: int | None
    value: int = 0
    shift: int = arm.ARM_SFT_INVALID
    amount: int = 0

    def of(self, registers: Callable[[int], int]) -> int:
        if self.register is None:
            return self.value & MASK
        value = registers(self.register)
        amount = registers(self.amount) & 255 if self.shift > arm.ARM_SFT_RRX else self.amount
        kind = self.shift - 5 if self.shift > arm.ARM_SFT_RRX else self.shift
        return shifted(value, kind, amount)


def shifted(value: int, kind: int, amount: int) -> int:
    if kind == arm.ARM_SFT_INVALID or not amount:
        return value
    if kind == arm.ARM_SFT_LSL:
        return value << amount & MASK
    if kind == arm.ARM_SFT_LSR:
        return value >> amount
    if kind == arm.ARM_SFT_ASR:
        return (value - ((value & NEGATIVE) << 1) >> amount) & MASK
    amount %= 32
    return (value >> amount | value << 32 - amount) & MASK


def signed(value: int) -> int:
    return value - ((value & NEGATIVE) << 1)


@dataclass(frozen=True)
class Setter:
    address: int
    operation: int
    left: Operand
    right: Operand
    is_chained: bool

    def carries(self, registers: Callable[[int], int], flags: int) -> bool:
        left, right = self.left.of(registers), self.right.of(registers)
        if self.operation in REVERSED:
            left, right = right, left
        carry = bool(flags & CARRY) if self.is_chained else self.operation in DIFFERENCES
        return left >= right + (not carry) if self.operation in DIFFERENCES else left + right + carry > MASK

    def distance(self, registers: Callable[[int], int], flags: int) -> int:
        left, right = self.left.of(registers), self.right.of(registers)
        if self.operation in REVERSED:
            left, right = right, left
        if self.operation in DIFFERENCES:
            borrowed = self.is_chained and not flags & CARRY
            return signed(left - right - borrowed & MASK)
        return signed(left + right + (self.is_chained and bool(flags & CARRY)) & MASK)


def operand_of(raw: arm.ArmOp) -> Operand | None:
    if raw.type == arm.ARM_OP_IMM:
        return Operand(None, raw.imm)
    if raw.type != arm.ARM_OP_REG or raw.shift.type == arm.ARM_SFT_RRX:
        return None
    return Operand(raw.reg, 0, raw.shift.type, raw.shift.value)


def setter_of(found: Instruction) -> Setter | None:
    raw = found.raw
    if raw.id not in DIFFERENCES | SUMS:
        return None
    operands = [operand_of(each) for each in raw.operands]
    if len(operands) == 3:
        operands = operands[1:]
    if len(operands) != 2 or None in operands:
        return None
    return Setter(found.address, raw.id, operands[0], operands[1], raw.id in CHAINED)


@dataclass(frozen=True)
class Flags:
    feeds: dict[int, frozenset[int]]
    setters: dict[int, Setter]
    lows: frozenset[int]

    def equalities(self, code: Code, infeasible: frozenset[Impossible]) -> set[int]:
        return {address for address, readers in self.feeds.items() if self._matters(code, address, readers, infeasible)}

    def _matters(self, code: Code, address: int, readers: frozenset[int], infeasible: frozenset[Impossible]) -> bool:
        conditions = [(reader, code.instructions[reader].condition) for reader in readers]
        if address not in self.setters and all(condition in CARRY_ONLY for _, condition in conditions):
            return False
        if (address, EQUAL) in infeasible:
            return False
        return not any((reader, SIDES[holds(condition, WHEN_EQUAL)]) in infeasible for reader, condition in conditions)


def flags_of(code: Code) -> Flags:
    feeds: dict[int, set[int]] = {}
    lows: set[int] = set()
    seen: set[tuple[int, int]] = set()
    todo = [(code.function.address, 0)]
    while todo:
        address, last = todo.pop()
        if (address, last) in seen:
            continue
        seen.add((address, last))
        found = code.instructions[address]
        if found.is_conditional and last:
            feeds.setdefault(last, set()).add(address)
        if found.raw.id in CHAINED and last:
            lows.add(last)
        lasts = {address} if found.raw.update_flags else {last}
        if found.is_conditional:
            lasts.add(last)
        todo.extend((target, each) for target, _ in found.edges for each in lasts)
    kept = {address: frozenset(readers) for address, readers in feeds.items()}
    setters = {address: setter for address in kept.keys() | lows if (setter := setter_of(code.instructions[address])) is not None}
    return Flags(kept, setters, frozenset(lows))
