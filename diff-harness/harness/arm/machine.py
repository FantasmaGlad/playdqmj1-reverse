from __future__ import annotations

import struct
from collections.abc import Callable, Iterable

from unicorn import (
    UC_ARCH_ARM,
    UC_HOOK_CODE,
    UC_HOOK_MEM_UNMAPPED,
    UC_HOOK_MEM_WRITE,
    UC_MODE_ARM,
    Uc,
    UcError,
)
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_SP,
)

from harness.arm.addresses import MEMORY_SIZES, Bits, Memory, routine_name

ARGUMENTS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
CONTEXT_REGISTERS = (UC_ARM_REG_R4, UC_ARM_REG_R5)
INSTRUCTION_LIMIT = 20_000_000
RETURN = (0xE12FFF1E,)
RETURN_ONE = (0xE3A00001, 0xE12FFF1E)
WORD = 0xFFFFFFFF
INSTRUCTION_SIZE = 4


class ArmFault(Exception):
    pass


class Machine:
    def __init__(self) -> None:
        self._engine = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        for start, size in MEMORY_SIZES.items():
            self._engine.mem_map(start, size)
        self._stray: tuple[int, int] | None = None
        self._last_stop = int(Memory.STOP)
        self._engine.hook_add(UC_HOOK_MEM_UNMAPPED, self._on_stray_access)

    def _on_stray_access(self, engine, _access, address, _size, _value, _data) -> bool:
        self._stray = engine.reg_read(UC_ARM_REG_PC), address
        return False

    def on_execute(self, address: int, action: Callable[[], None]) -> None:
        self._engine.hook_add(UC_HOOK_CODE, lambda *_: action(), begin=address, end=address)

    def argument(self, index: int) -> int:
        return self._engine.reg_read(ARGUMENTS[index])

    def stack(self, offset: int) -> int:
        return self._engine.reg_read(UC_ARM_REG_SP) + offset

    def caller(self) -> int:
        return self._engine.reg_read(UC_ARM_REG_LR) - INSTRUCTION_SIZE

    def write(self, address: int, data: bytes) -> None:
        self._engine.mem_write(address, bytes(data))

    def write_words(self, address: int, words: Iterable[int]) -> None:
        words = tuple(words)
        self.write(address, struct.pack(f"<{len(words)}I", *(word & WORD for word in words)))

    def w8(self, address: int, value: int) -> None:
        self.write(address, bytes((value & 0xFF,)))

    def w16(self, address: int, value: int) -> None:
        self.write(address, struct.pack("<H", value & 0xFFFF))

    def w32(self, address: int, value: int) -> None:
        self.write(address, struct.pack("<I", value & WORD))

    def read(self, address: int, size: int) -> bytes:
        return bytes(self._engine.mem_read(address, size))

    def r8(self, address: int) -> int:
        return self.read(address, 1)[0]

    def r16(self, address: int) -> int:
        return struct.unpack("<H", self.read(address, 2))[0]

    def s16(self, address: int) -> int:
        return struct.unpack("<h", self.read(address, 2))[0]

    def r32(self, address: int) -> int:
        return struct.unpack("<I", self.read(address, 4))[0]

    def call(
        self, routine: int, *arguments: int, limit: int = INSTRUCTION_LIMIT,
        stop: int = Memory.STOP,
    ) -> int:
        self._engine.reg_write(UC_ARM_REG_LR, Memory.STOP)
        for register, value in zip(ARGUMENTS, arguments, strict=False):
            self._engine.reg_write(register, value & WORD)
        self._run(routine, stop, limit)
        return self._engine.reg_read(UC_ARM_REG_R0)

    def run_span(self, start: int, stop: int, context: int, limit: int = INSTRUCTION_LIMIT) -> None:
        for register in CONTEXT_REGISTERS:
            self._engine.reg_write(register, context)
        self._run(start, stop, limit)

    def run_until_written(
        self, start: int, address: int, context: int, limit: int = INSTRUCTION_LIMIT
    ) -> int:
        written: list[int] = []

        def halt(engine, _access, _address, _size, value, _data) -> None:
            written.append(value)
            engine.emu_stop()

        for register in CONTEXT_REGISTERS:
            self._engine.reg_write(register, context)
        self._engine.reg_write(UC_ARM_REG_LR, Memory.STOP)
        hook = self._engine.hook_add(UC_HOOK_MEM_WRITE, halt, begin=address, end=address)
        try:
            self._emulate(start, Memory.STOP, limit)
        finally:
            self._engine.hook_del(hook)
        if not written:
            raise ArmFault(f"{routine_name(start)}: nothing is written at {address:#010x}")
        return written[0]

    def _run(self, start: int, stop: int, limit: int) -> None:
        self._emulate(start, stop, limit)
        reached = self._engine.reg_read(UC_ARM_REG_PC)
        if reached != stop:
            raise ArmFault(
                f"{routine_name(start)}: at {reached:#010x} after {limit} instructions, "
                f"expected to stop at {int(stop):#010x}"
            )

    def _emulate(self, start: int, stop: int, limit: int) -> None:
        self._stray = None
        if stop != self._last_stop:
            self._engine.ctl_remove_cache(stop, stop + 4)
            self._last_stop = stop
        self._engine.reg_write(UC_ARM_REG_SP, Memory.STACK)
        try:
            self._engine.emu_start(start, stop, count=limit)
        except UcError as error:
            raise ArmFault(f"{routine_name(start)}: {error}{self._stray_text()}") from error

    def _stray_text(self) -> str:
        if self._stray is None:
            return ""
        return f" at {self._stray[0]:#010x} for address {self._stray[1]:#010x}"


def field(record: bytes, bits: Bits) -> int:
    return record[bits.offset] >> bits.shift & ((1 << bits.width) - 1)


def turns(record: bytes, bits: Bits) -> int:
    return record[bits.turns_offset] >> bits.turns_shift & ((1 << bits.turns_width) - 1)
