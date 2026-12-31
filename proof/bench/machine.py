from __future__ import annotations

import zlib
from collections import Counter
from collections.abc import Callable

from unicorn import (
    UC_ARCH_ARM,
    UC_HOOK_BLOCK,
    UC_HOOK_MEM_READ,
    UC_HOOK_MEM_UNMAPPED,
    UC_HOOK_MEM_WRITE,
    UC_MEM_FETCH_UNMAPPED,
    UC_MODE_ARM,
    UC_PROT_ALL,
    UC_PROT_READ,
    UC_PROT_WRITE,
    Uc,
    UcError,
)
from unicorn import arm_const as names

from bench.case import Access, Call, Case, Outcome
from bench.layout import REGISTERS, Layout
from bench.objects import content_for, end_of, given_by
from bench.program import LARGEST_PROGRAM, OURS
from bench.states import PAGE, State, lazy_page
from bench.types import Kind

STOP = 0x027FF000
TOP = 0x027E3C00
DEPTH = 0x3000
FRAME = 0x400
FLOOR = TOP - DEPTH
CEILING = TOP + FRAME
DEVICES = ((0x04000000, 0x04002000), (0x04100000, 0x04100020))
DISPLAY, DISPLAY_END = 0x05000000, 0x08000000
MOST_PAGES = 400
TRANSLATED = 32 << 20
LAST_PAGE = 0xFFFFF000
MOST_INSTRUCTIONS = 200_000
MOST_WRITTEN = 1 << 17
MOST_WRITERS = 1024
MOST_CALLS = 32
TOO_MANY_CALLS, ENDLESS = "too many calls", "endless"
USER_MODE, THUMB_BIT = 0x1F, 0x20
SAVED = 0x5AFE0000
ARGUMENTS = tuple(names.UC_ARM_REG_R0 + rank for rank in range(REGISTERS))
KEPT = tuple(names.UC_ARM_REG_R0 + rank for rank in range(4, 12))
LEFT = tuple(zip((*ARGUMENTS[1:], names.UC_ARM_REG_R12), (0xBAD10001, 0xBAD10002, 0xBAD10003, 0xBAD1000C), strict=True))
WORD = (1 << 32) - 1


def is_device(address: int) -> bool:
    return any(low <= address < high for low, high in DEVICES)


class Setting:
    def __init__(self, state: State, program: bytes, known: frozenset[int], layouts: Callable[[int], Layout], through: bool) -> None:
        self.state, self.program, self.known, self.layouts, self.through = state, program, known, layouts, through
        self.cuts: frozenset[int] = frozenset()
        self.most_instructions = MOST_INSTRUCTIONS
        self.has_buffers = False
        self.most_calls = MOST_CALLS
        self.runnable: tuple[tuple[int, int], ...] = ()


class Processor:
    def __init__(self, setting: Setting, inside: tuple[tuple[int, int], ...]) -> None:
        self.setting, self.inside = setting, inside
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        self.uc.ctl_set_tcg_buffer_size(TRANSLATED)
        self.uc.ctl_set_cpu_model(names.UC_CPU_ARM_946)
        for address, content in setting.state.parts:
            self.uc.mem_map(address, len(content))
            self.uc.mem_write(address, content)
        self._forbid(setting.runnable)
        self.uc.mem_map(OURS, LARGEST_PROGRAM)
        self.uc.mem_write(OURS, setting.program)
        self.uc.mem_map(STOP, PAGE)
        for low, high in DEVICES:
            self.uc.mem_map(low, high - low + PAGE - 1 & -PAGE)
        self.pages: set[int] = set()
        self.before: dict[int, int] = {}
        self.frame = self.read(TOP, FRAME)
        self.blocks: set[tuple[int, int]] = set()
        self.work = 0
        self.saved_slots: frozenset[int] | None = None
        self.on_load: Callable[[int], None] | None = None
        self.on_store: Callable[[int, int, int], None] | None = None
        self.handles: list[int] = []
        self.is_broken = False
        self._clear(None)
        self.hook(UC_HOOK_MEM_WRITE, self._on_write)
        self.hook(UC_HOOK_MEM_READ, self._on_read)
        self.hook(UC_HOOK_MEM_UNMAPPED, self._on_unmapped)
        if setting.through:
            for low, high in inside:
                self.hook(UC_HOOK_BLOCK, self._on_own_block, begin=low, end=high - 1)
            for address in setting.cuts:
                self.hook(UC_HOOK_BLOCK, self._on_cut, begin=address, end=address)
        else:
            self.hook(UC_HOOK_BLOCK, self._on_block)

    def _forbid(self, runnable: tuple[tuple[int, int], ...]) -> None:
        if not runnable:
            return
        for start, content in self.setting.state.parts:
            self.uc.mem_protect(start, len(content), UC_PROT_READ | UC_PROT_WRITE)
        for low, high in runnable:
            self.uc.mem_protect(low & -PAGE, (high + PAGE - 1 & -PAGE) - (low & -PAGE), UC_PROT_ALL)

    def _clear(self, case: Case | None) -> None:
        self.base: dict[int, int] = {}
        self.now: dict[int, int] = {}
        self.since: dict[int, int] = {}
        self.written = bytearray(DEPTH + FRAME)
        self.reads: dict[tuple[int, int], None] = {}
        self.late: dict[tuple[int, int], Counter[int]] = {}
        self.sites: list[int] = []
        self.writes: dict[tuple[int, int], None] = {}
        self.events: list[Call | Access] = []
        self.turns: dict[int, int] = {}
        self.fault: str | None = None
        self.is_wild = False
        self.called: int | None = None
        self.salt: int | None = None
        self.escaped = False
        self.writers: dict[int, int] = {}
        self.case = case
        self.top = TOP
        self.declared = self.ceiling = CEILING

    def _on_unmapped(self, uc: Uc, access: int, address: int, size: int, _value: int, _data: object) -> bool:
        if access == UC_MEM_FETCH_UNMAPPED:
            return False
        return self._map(address, size)

    def _map(self, address: int, size: int) -> bool:
        self.is_wild = self.is_wild or not DISPLAY <= address < DISPLAY_END
        if address + size > LAST_PAGE:
            self.fault = self.fault or "end of the memory"
            return False
        if len(self.pages) >= MOST_PAGES:
            self.fault = "too many pages"
            return False
        for page in {address & -PAGE, address + size - 1 & -PAGE}:
            if page not in self.pages:
                self.uc.mem_map(page, PAGE)
                self.uc.mem_write(page, lazy_page(page))
                self.pages.add(page)
        return True

    def read(self, address: int, size: int) -> bytes:
        try:
            return bytes(self.uc.mem_read(address, size))
        except UcError:
            return b"".join(lazy_page(at & -PAGE)[at % PAGE : at % PAGE + 1] for at in range(address, address + size))

    def pristine(self, address: int, size: int) -> int:
        content = enumerate(self.read(address, size), address)
        return int.from_bytes(bytes(self.before.get(at, byte) for at, byte in content), "little")

    def given(self, address: int, size: int) -> int:
        content = enumerate(self.read(address, size), address)
        return int.from_bytes(bytes(self.base.get(at, byte) for at, byte in content), "little")

    def _remember(self, address: int, size: int) -> bool:
        try:
            content = self.uc.mem_read(address, size)
        except UcError:
            if not self._map(address, size):
                return False
            content = self.uc.mem_read(address, size)
        for at, byte in enumerate(content, address):
            if at not in self.base:
                self.base[at] = byte
                self.before.setdefault(at, byte)
        return True

    def _on_write(self, _uc: Uc, _access: int, address: int, size: int, value: int, _data: object) -> None:
        value &= (1 << 8 * size) - 1
        self.work += 1
        if self.on_store is not None:
            self.on_store(address, size, value)
        if address % size:
            self.fault = self.fault or "unaligned"
        if self.owns(address):
            self.written[address - FLOOR : address - FLOOR + size] = b"\1" * size
            if self.setting.has_buffers and self.saved_slots is not None and len(self.writers) < MOST_WRITERS:
                at = self.uc.reg_read(names.UC_ARM_REG_PC)
                self.writers.update((place, at) for place in range(address, address + size))
            return
        if size == 4 and self._points_home(value) and self._is_own():
            self.escaped = True
        if address >> 24 == 4 and is_device(address):
            self.events.append(Access("write", address, size, value, self._newly_changed()))
            return
        if DISPLAY <= address < DISPLAY_END:
            self.events.append(Access("write", address, size, value))
        self.writes[address, size] = None
        self._note(address, size, value)
        if len(self.base) > MOST_WRITTEN:
            self.fault = self.fault or "too many writes"
            self.uc.emu_stop()

    def owns(self, address: int) -> bool:
        return FLOOR <= address < self.ceiling

    def _points_home(self, value: int) -> bool:
        return self.owns(value) and value >= self.uc.reg_read(names.UC_ARM_REG_SP)

    def _is_own(self) -> bool:
        at = self.uc.reg_read(names.UC_ARM_REG_PC)
        return any(low <= at < high for low, high in self.inside)

    def _newly_changed(self) -> dict[int, int]:
        found = {at: self.now[at] for at, held in self.since.items() if self.now[at] != held}
        self.since.clear()
        return found

    def _changed(self) -> dict[int, int]:
        return {at: byte for at, byte in self.now.items() if byte != self.base[at]}

    def _note(self, address: int, size: int, value: int) -> None:
        for at in range(address, address + size):
            if at not in self.base and not self._remember(address, size):
                return
            self.since.setdefault(at, self.now.get(at, self.base[at]))
            self.now[at] = value & 255
            value >>= 8

    def _on_read(self, uc: Uc, _access: int, address: int, size: int, _value: int, _data: object) -> None:
        self.work += 1
        if address % size:
            self.fault = self.fault or "unaligned"
        if self.owns(address):
            if address >= self.top:
                if address >= self.declared:
                    self.fault = self.fault or "undeclared argument"
            elif not self.written[address - FLOOR]:
                self.fault = self.fault or "undefined"
        elif address >> 24 == 4 and is_device(address):
            turn = self.turns.get(address, 0)
            self.turns[address] = turn + 1
            devices = self.case.devices
            value = devices[(turn + self._mixed(address)) % len(devices)] & (1 << 8 * size) - 1
            uc.mem_write(address, value.to_bytes(size, "little"))
            self.events.append(Access("read", address, size, value))
        else:
            if self.on_load is not None:
                self.on_load(address)
            self.reads[address, size] = None
            if self.sites:
                turns = self.late.setdefault((address, size), Counter())
                turns[len(self.sites)] += 1

    def _mixed(self, address: int) -> int:
        if self.salt is None:
            self.salt = zlib.crc32(repr(self.case.devices).encode())
        return (address ^ self.salt) * 0x9E3779B1 >> 16

    def _on_own_block(self, _uc: Uc, address: int, size: int, _data: object) -> None:
        self.blocks.add((address, size))

    def _on_cut(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        if address != self.start:
            self.called = address
            uc.emu_stop()

    def _on_block(self, uc: Uc, address: int, size: int, _data: object) -> None:
        for low, high in self.inside:
            if low <= address < high:
                self.blocks.add((address, size))
                return
        if address != STOP:
            self.called = address
            uc.emu_stop()

    def hook(self, kind: int, call: Callable[..., object], begin: int = 1, end: int = 0) -> None:
        self.handles.append(self.uc.hook_add(kind, call, None, begin, end))

    def close(self) -> None:
        for handle in self.handles:
            self.uc.hook_del(handle)
        del self.uc

    @property
    def is_worn(self) -> bool:
        return self.is_broken or len(self.pages) > MOST_PAGES // 2

    def _undo(self) -> None:
        for address, byte in self.before.items():
            self.uc.mem_write(address, bytes((byte,)))
        self.before.clear()

    def _prepare(self, start: int, is_thumb: bool, case: Case) -> bool:
        self._undo()
        self._clear(case)
        self.start = start
        for address, value, size in case.memory:
            if not self._remember(address, size):
                return False
            content = (value & (1 << 8 * size) - 1).to_bytes(size, "little")
            self.uc.mem_write(address, content)
            self.base.update(enumerate(content, address))
        self.top = TOP - 4 * case.is_lowered
        self.uc.mem_write(FLOOR, bytes((case.poison,)) * DEPTH + self.frame)
        self.uc.mem_write(self.top, b"".join((word & WORD).to_bytes(4, "little") for word in case.stack))
        self.ceiling = self.top + 4 * len(case.stack)
        self.written[self.top - FLOOR : self.ceiling - FLOOR] = b"\1" * 4 * len(case.stack)
        write = self.uc.reg_write
        write(names.UC_ARM_REG_CPSR, USER_MODE | THUMB_BIT * is_thumb)
        for register, value in zip(ARGUMENTS, case.registers, strict=True):
            write(register, value & WORD)
        for rank, register in enumerate(KEPT):
            write(register, SAVED + rank)
        write(names.UC_ARM_REG_R12, 0xDEAD000C)
        write(names.UC_ARM_REG_SP, self.top)
        write(names.UC_ARM_REG_LR, STOP)
        return True

    def run(self, start: int, is_thumb: bool, case: Case, declared: int = FRAME) -> Outcome:
        if not self._prepare(start, is_thumb, case):
            return self._outcome()
        self.declared = self.top + declared
        at, rank = start | is_thumb, 0
        while True:
            self.called = None
            try:
                self.uc.emu_start(at, STOP, count=self.setting.most_instructions)
            except UcError:
                self.is_broken = True
                self.fault = self.fault or "fault"
                return self._outcome()
            if self.called is None:
                if self.uc.reg_read(names.UC_ARM_REG_PC) != STOP:
                    self.fault = self.fault or ENDLESS
                return self._outcome()
            if self.called & ~1 not in self.setting.known:
                self.fault = self.fault or "wild call"
                return self._outcome()
            if rank == self.setting.most_calls:
                self.fault = self.fault or TOO_MANY_CALLS
                return self._outcome()
            self._answer(self.called & ~1, rank)
            rank += 1
            at = self.uc.reg_read(names.UC_ARM_REG_LR)
            flags = self.uc.reg_read(names.UC_ARM_REG_CPSR)
            self.uc.reg_write(names.UC_ARM_REG_CPSR, flags & ~THUMB_BIT | THUMB_BIT * (at & 1))

    def _answer(self, callee: int, rank: int) -> None:
        case, layout = self.case, self.setting.layouts(callee)
        stack = self.uc.reg_read(names.UC_ARM_REG_SP)
        arguments, filled = [], []
        for word, kind in enumerate(layout.words):
            if kind.form == "padding":
                continue
            if word < REGISTERS:
                value = self.uc.reg_read(ARGUMENTS[word])
            else:
                value = int.from_bytes(self.read(stack + 4 * (word - REGISTERS), 4), "little")
            arguments.append(self._token(value, kind, callee, word) if self.owns(value) else value)
            if self.owns(value) and kind.form == "pointer" and kind.size and not kind.is_constant:
                filled.append((word, value, min(kind.size, CEILING - value)))
        site = self.uc.reg_read(names.UC_ARM_REG_LR)
        self.sites.append(site)
        self.events.append(Call(callee, site, tuple(arguments), self._newly_changed()))
        self._return(layout, case.answers, rank)
        for address, value, size in case.storm.get(rank, ()):
            if self._remember(address, size):
                self._note(address, size, value)
                self.uc.mem_write(address, (value & (1 << 8 * size) - 1).to_bytes(size, "little"))
        for word, address, size in filled:
            self.uc.mem_write(address, content_for(self.case.fills, rank, word, size))
            self.written[address - FLOOR : address - FLOOR + size] = b"\1" * size

    def _return(self, layout: Layout, answers: tuple[int, ...], rank: int) -> None:
        kind = layout.result
        self.uc.reg_write(ARGUMENTS[0], given_by(kind, answers[rank % len(answers)]) & WORD)
        for register, garbage in LEFT:
            self.uc.reg_write(register, garbage)
        if kind.form == "wide":
            self.uc.reg_write(ARGUMENTS[1], answers[(rank + 1) % len(answers)] & WORD)

    def _token(self, value: int, kind: Kind, callee: int, word: int) -> tuple:
        size = min(kind.size if kind.form == "pointer" else 0, CEILING - value)
        content, written = self.read(value, size), self.written[value - FLOOR : value - FLOOR + size]
        shown = tuple(byte if mark else None for byte, mark in zip(content, written, strict=True))
        held = (int.from_bytes(content[at : at + 4], "little") for at in range(-value % 4, size - 3, 4) if all(written[at : at + 4]))
        self.escaped = self.escaped or any(self._points_home(word) for word in held)
        past = value + size
        after = bytes(self.written[past - FLOOR : max(past, self.declared) - FLOOR])
        end = None if self.saved_slots is None else end_of(kind, after, past, self.top, self.saved_slots, self.writers)
        return "stack", shown, (callee, word, end) if end else None

    def _outcome(self) -> Outcome:
        read = self.uc.reg_read
        is_saved = read(names.UC_ARM_REG_SP) == self.top and all(read(register) == SAVED + rank for rank, register in enumerate(KEPT))
        return Outcome(read(ARGUMENTS[0]), read(ARGUMENTS[1]), is_saved, self._changed(), self.events, self.fault, self.is_wild, self.escaped)
