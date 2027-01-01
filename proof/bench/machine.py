from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping

from unicorn import (
    UC_HOOK_BLOCK,
    UC_HOOK_MEM_READ,
    UC_HOOK_MEM_UNMAPPED,
    UC_HOOK_MEM_WRITE,
    UC_MEM_FETCH_UNMAPPED,
    Uc,
    UcError,
)
from unicorn import arm_const as names

from bench.aimed import Aim, Stored, aims_of, told_by
from bench.case import ENDLESS, UNDEFINED, Access, Call, Case, Outcome, Told
from bench.contexts import Contexts
from bench.formats import add_asked, asked_at
from bench.layout import REGISTERS, Layout
from bench.memory import DISPLAY, DISPLAY_END, STOP, Memory
from bench.objects import answered_by, content_for, end_of, mixed
from bench.setting import GARBAGE, Setting, is_device
from bench.types import Kind

TOP = 0x027E3C00
DEPTH = 0x3000
FRAME, ROOM = 0x400, 0x100
FLOOR = TOP - DEPTH
CEILING = TOP + FRAME
MOST_WRITTEN = 1 << 17
MOST_WRITERS = 1024
TOO_MANY_CALLS = "too many calls"
USER_MODE, THUMB_BIT = 0x1F, 0x20
SAVED = 0x5AFE0000
ARGUMENTS = tuple(names.UC_ARM_REG_R0 + rank for rank in range(REGISTERS))
KEPT = tuple(names.UC_ARM_REG_R0 + rank for rank in range(4, 12))
LOOSE = "a format of the memory that asks for words"
WORD = (1 << 32) - 1


class Processor(Memory):
    def __init__(self, setting: Setting, inside: tuple[tuple[int, int], ...]) -> None:
        super().__init__(setting)
        self.inside = inside
        self.frame = self.read(TOP, FRAME)
        self.blocks: set[tuple[int, int]] = set()
        self.block, self.is_first_time = (0, 0), False
        self.work = 0
        self.halts_on: frozenset[bool] = frozenset()
        self.shift = 0
        self.saved_slots: frozenset[int] | None = None
        self.named: int | None = None
        self.unset: dict[int, str] = {}
        self.pointed: Mapping[int, Mapping[int, int]] = {}
        self.unpassed: dict[int, str] = {}
        self.lent: dict[int, str] = {}
        self.met: set[str] = set()
        self.on_load: Callable[[int], None] | None = None
        self.on_store: Callable[[int, int, int], None] | None = None
        self.handles: list[int] = []
        self._clear(None)
        self.hook(UC_HOOK_MEM_WRITE, self._on_write)
        self.hook(UC_HOOK_MEM_READ, self._on_read)
        self.hook(UC_HOOK_MEM_UNMAPPED, self._on_unmapped)
        self.contexts = Contexts(self)
        if setting.through:
            for low, high in inside:
                self.hook(UC_HOOK_BLOCK, self._on_own_block, begin=low, end=high - 1)
            for address in setting.cuts:
                self.hook(UC_HOOK_BLOCK, self._on_cut, begin=address, end=address)
            for address in setting.formatted:
                self.hook(UC_HOOK_BLOCK, self._on_formatted, begin=address, end=address)
        else:
            self.hook(UC_HOOK_BLOCK, self._on_block)

    def _clear(self, case: Case | None) -> None:
        self.forget()
        self.now: dict[int, int] = {}
        self.since: dict[int, int] = {}
        self.written = bytearray(DEPTH + FRAME)
        self.reads: dict[tuple[int, int], None] = {}
        self.late: dict[tuple[int, int], Counter[int]] = {}
        self.sites: list[int] = []
        self.loose: dict[int, tuple[int, int]] = {}
        self.lent.clear()
        self.unwritten: int | None = None
        self.writes: dict[tuple[int, int], None] = {}
        self.events: list[Call | Access] = []
        self.turns: dict[int, int] = {}
        self.called: int | None = None
        self.held_aims: set[int] = set()
        self.escaped = False
        self.writers: dict[int, int] = {}
        self.aimed: dict[int, Stored] = {}
        self.log: list[tuple[int, int, int, Told]] = []
        self.entry, self.depth, self.is_entering = 0, FLOOR, False
        self.first_entry: tuple[int, int] | None = None
        self.handed = WORD
        self.is_halted = self.is_excused = self.is_alone = False
        self.case = case
        self.top = TOP
        self.declared = self.ceiling = CEILING

    def _on_unmapped(self, uc: Uc, access: int, address: int, size: int, _value: int, _data: object) -> bool:
        if access == UC_MEM_FETCH_UNMAPPED:
            return False
        return self.map_page(address, size)

    def _on_write(self, _uc: Uc, _access: int, address: int, size: int, value: int, _data: object) -> None:
        value &= (1 << 8 * size) - 1
        self.work += 1
        if self.is_entering and not self._is_own():
            self._enter()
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
        if size == 4 and self.owns(value):
            self.aimed[address] = Stored(value, self.entry, self.depth)
            self.escaped = self.escaped or self._points_home(value) and self._is_own()
        if address >> 24 == 4 and is_device(address):
            self.events.append(Access("write", address, size, value, *self._told_since()))
            return
        if DISPLAY <= address < DISPLAY_END:
            self.events.append(Access("write", address, size, value))
        self.writes[address, size] = None
        if not self.contexts.holds(address) or not self.remember(address, size):
            self._note(address, size, value)
        if len(self.base) > MOST_WRITTEN:
            self.fault = self.fault or "too many writes"
            self.uc.emu_stop()

    def _enter(self) -> None:
        self.is_entering = False
        self.entry, self.depth = (self.uc.reg_read(each) for each in (names.UC_ARM_REG_PC, names.UC_ARM_REG_SP))
        self.first_entry = self.first_entry or (self.entry, self.top - self.depth)

    def _aims(self) -> dict[int, Aim]:
        return aims_of(self.aimed, self.now, self._shown_at) if self.aimed else {}

    def _shown_at(self, address: int) -> tuple[int | None, ...]:
        content, written = self.read(address, 4), self.written[address - FLOOR : address - FLOOR + 4]
        if len(written) == 4 and all(written) and self.owns(int.from_bytes(content, "little")):
            return (None,)
        return tuple(byte if mark else None for byte, mark in zip(content, written, strict=False))

    def owns(self, address: int) -> bool:
        return FLOOR <= address < self.ceiling

    def _points_home(self, value: int) -> bool:
        return self.owns(value) and value >= self.uc.reg_read(names.UC_ARM_REG_SP)

    def _is_own(self) -> bool:
        at = self.uc.reg_read(names.UC_ARM_REG_PC)
        return any(low <= at < high for low, high in self.inside)

    def _told_since(self) -> tuple[dict[int, int], dict[int, Aim]]:
        aims = self._aims()
        lost = {word + rank for word in self.held_aims - aims.keys() for rank in range(4)}
        found = {at: self.now[at] for at, held in self.since.items() if self.now[at] != held or at in lost}
        self.since, self.held_aims = {}, set(aims)
        return found, aims

    def _changed(self) -> dict[int, int]:
        return {at: byte for at, byte in self.now.items() if byte != self.base[at]}

    def _note(self, address: int, size: int, value: int) -> None:
        self.log.append((len(self.events), address, size, told_by(self.aimed.get(address), value)))
        for at in range(address, address + size):
            if at not in self.base and not self.remember(address, size):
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
                self._read_undefined(address)
        elif address >> 24 == 4 and is_device(address):
            turn = self.turns.get(address, 0)
            self.turns[address] = turn + 1
            devices = self.case.devices
            value = devices[(turn + mixed(devices, address)) % len(devices)] & (1 << 8 * size) - 1
            uc.mem_write(address, value.to_bytes(size, "little"))
            self.events.append(Access("read", address, size, value))
        else:
            if self.on_load is not None:
                self.on_load(address)
            self.reads[address, size] = None
            if self.sites:
                turns = self.late.setdefault((address, size), Counter())
                turns[len(self.sites)] += 1

    def _read_undefined(self, address: int) -> None:
        word = address & -4
        row = self.unset.get(self.top - word) or self.lent.get(word)
        if row is not None and self.fault is None:
            self.halt_unset(row, False)
            return
        if self.fault is None:
            self.fault, self.unwritten = UNDEFINED, self.top - word
        if self.is_halted or (self.escaped or address >= self.handed) not in self.halts_on:
            return
        self._halt()

    def halt_unset(self, row: str, is_alone: bool = True) -> None:
        self.met.add(row)
        self.is_excused, self.is_alone = True, is_alone
        self.fault = UNDEFINED
        self._halt()

    def leave_below(self, top: int) -> None:
        if self.owns(top):
            self.written[: top - FLOOR] = bytes(top - FLOOR)

    def _halt(self) -> None:
        self.is_halted = True
        (start, size), at = self.block, self.uc.reg_read(names.UC_ARM_REG_PC)
        if self.is_first_time and start <= at < start + size:
            self.blocks.discard(self.block)
            self.blocks.add((start, at - start))
        self.uc.emu_stop()

    def _on_own_block(self, _uc: Uc, address: int, size: int, _data: object) -> None:
        self.is_entering = True
        self._note_block(address, size)

    def _note_block(self, address: int, size: int) -> None:
        self.block = address, size
        self.is_first_time = self.block not in self.blocks
        self.blocks.add(self.block)

    def _on_cut(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        if address != self.start:
            self.called = address
            uc.emu_stop()

    def _on_formatted(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        site = uc.reg_read(names.UC_ARM_REG_LR)
        if any(low <= site < high for low, high in self.inside):
            asked = asked_at(self, self.setting.layouts(address))
            if not asked.is_constant and (asked.words or asked.refusal):
                self.fault, self.loose[site] = self.fault or LOOSE, (asked.address, len(asked.words))

    def _on_block(self, uc: Uc, address: int, size: int, _data: object) -> None:
        for low, high in self.inside:
            if low <= address < high:
                self._note_block(address, size)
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

    def _prepare(self, start: int, is_thumb: bool, case: Case) -> bool:
        self.undo()
        self._clear(case)
        self.start = start
        for address, value, size in case.memory:
            if not self.remember(address, size):
                return False
            content = (value & (1 << 8 * size) - 1).to_bytes(size, "little")
            self.uc.mem_write(address, content)
            self.base.update(enumerate(content, address))
        self.top = TOP - 4 * case.is_lowered + self.shift
        self.uc.mem_write(FLOOR, bytes((case.poison,)) * DEPTH + self.frame)
        self.uc.mem_write(self.top, b"".join((word & WORD).to_bytes(4, "little") for word in case.stack))
        self.ceiling = self.top - self.shift + 4 * len(case.stack) + ROOM * self.setting.through
        self.written[self.top - FLOOR : self.top + 4 * len(case.stack) - FLOOR] = b"\1" * 4 * len(case.stack)
        self.uc.context_restore(self.untouched)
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
            if self.is_halted:
                return self._outcome()
            rank += 1
            at = self.uc.reg_read(names.UC_ARM_REG_LR)
            flags = self.uc.reg_read(names.UC_ARM_REG_CPSR)
            self.uc.reg_write(names.UC_ARM_REG_CPSR, flags & ~THUMB_BIT | THUMB_BIT * (at & 1))

    def _answer(self, callee: int, rank: int) -> None:
        case, layout = self.case, self.setting.layouts(callee)
        arguments, filled, site, asked = [], [], self.uc.reg_read(names.UC_ARM_REG_LR), asked_at(self, layout)
        known = self.pointed.get(site & ~1, {}).get(callee, len(layout.words))
        for word, kind in enumerate(layout.words[:known]):
            if kind.form == "padding":
                continue
            value = self.word_at(word)
            self.handed = min(self.handed, value) if self.owns(value) else self.handed
            arguments.append(self._token(value, kind, callee, word) if self.owns(value) else value)
            if self.owns(value) and kind.form == "pointer" and kind.size and not kind.is_constant:
                filled.append((word, value, min(kind.size, CEILING - value)))
        if layout.is_variadic and not add_asked(self, asked, arguments, len(layout.words), site):
            return
        self.sites.append(site)
        self.events.append(Call(callee, site, tuple(arguments), *self._told_since(), known >= len(layout.words)))
        self._return(layout, case.answers, rank)
        for address, value, size in case.storm.get(rank, ()):
            if self.remember(address, size):
                self._note(address, size, value)
                self.uc.mem_write(address, (value & (1 << 8 * size) - 1).to_bytes(size, "little"))
        for word, address, size in filled:
            self.uc.mem_write(address, content_for(self.case.fills, rank, word, size))
            self.written[address - FLOOR : address - FLOOR + size] = b"\1" * size

    def word_at(self, word: int) -> int:
        if word < REGISTERS:
            return self.uc.reg_read(ARGUMENTS[word])
        return int.from_bytes(self.read(self.slot(word), 4), "little")

    def slot(self, word: int) -> int:
        return self.uc.reg_read(names.UC_ARM_REG_SP) + 4 * (word - REGISTERS)

    def marks(self, address: int, size: int) -> bytes:
        return bytes(self.written[address - FLOOR : address - FLOOR + size])

    def halt_undefined(self) -> None:
        self.fault, self.is_halted = UNDEFINED, True

    def _return(self, layout: Layout, answers: tuple[int, ...], rank: int) -> None:
        kind = layout.result
        self.uc.reg_write(ARGUMENTS[0], answered_by(layout, answers[rank % len(answers)], self.pristine) & WORD)
        for register, garbage in zip((*ARGUMENTS[1:], names.UC_ARM_REG_R12), GARBAGE, strict=True):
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
        return Outcome(
            read(ARGUMENTS[0]), read(ARGUMENTS[1]), is_saved, self._changed(), self.events, self.fault, self.is_wild, self.escaped,
            self.is_halted, self.is_alone, self._aims(), self.log, self.base,
        )
