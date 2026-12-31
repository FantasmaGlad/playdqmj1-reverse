from __future__ import annotations

from capstone import arm
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, Uc
from unicorn import arm_const as names

from bench.decode import Code, Instruction
from bench.flags import holds
from bench.machine import TOP, Processor
from bench.watch import saved_registers

ACCUMULATING = frozenset((arm.ARM_INS_SMLAL, arm.ARM_INS_UMLAL, arm.ARM_INS_SMLALBB, arm.ARM_INS_SMLALBT, arm.ARM_INS_SMLALTB, arm.ARM_INS_SMLALTT))
LOWERED = 4


class Early:
    def __init__(self, processor: Processor, code: Code, registers: tuple[str, ...]) -> None:
        self.processor, self.code = processor, code
        self.registers = {getattr(arm, f"ARM_REG_{name.upper()}"): name for name in registers}
        self.found: dict[str, int] = {}
        self.written: set[int] = set()
        saved = saved_registers(code)
        self.slots = {offset: register for offset, (_, register) in saved.items() if register in self.registers}
        saving = {address for address, _ in saved.values()}
        self.moves: dict[int, tuple[frozenset[int], frozenset[int]]] = {}
        for address, instruction in code.instructions.items():
            reads, writes = self._moves(instruction)
            if address not in saving and reads | writes:
                self.moves[address] = reads, writes
                processor.hook(UC_HOOK_CODE, self._on, address, address)
        for offset in self.slots:
            processor.hook(UC_HOOK_MEM_READ, self._on_slot, TOP - LOWERED + offset, TOP + offset + 3)

    def _moves(self, found: Instruction) -> tuple[frozenset[int], frozenset[int]]:
        reads, writes = found.raw.regs_access()
        both = {operand.reg for operand in found.raw.operands[:2]} if found.raw.id in ACCUMULATING else set()
        return self.registers.keys() & (both | set(reads)), frozenset(self.registers.keys() & set(writes))

    def begin(self) -> None:
        self.found, self.written = {}, set()

    def _note(self, register: int, address: int) -> None:
        if self.processor.fault is None:
            self.found.setdefault(self.registers[register], address)

    def _on(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        found = self.code.instructions[address]
        if found.is_conditional and not holds(found.condition, uc.reg_read(names.UC_ARM_REG_CPSR)):
            return
        reads, writes = self.moves[address]
        for register in reads - self.written:
            self._note(register, address)
        self.written |= writes

    def _on_slot(self, uc: Uc, _access: int, address: int, size: int, _value: int, _data: object) -> None:
        at, offset = uc.reg_read(names.UC_ARM_REG_PC), address - self.processor.top
        for slot, register in self.slots.items():
            if offset < slot + 4 and slot < offset + size:
                if register in self.moves.get(at, ((), ()))[1]:
                    self.written.discard(register)
                else:
                    self._note(register, at)
