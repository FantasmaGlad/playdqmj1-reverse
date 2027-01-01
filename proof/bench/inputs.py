from __future__ import annotations

import functools
import random
from collections.abc import Iterable
from dataclasses import replace

from capstone import arm

from bench.case import ANSWERS, DEVICES, FILL, FILLS, Call, Case, Cell, with_answer
from bench.decode import CALLS, Instruction
from bench.gamemap import Function
from bench.layout import REGISTERS
from bench.objects import POINTERS
from bench.pointed import likely_words
from bench.subject import Subject
from bench.types import WORD_KIND, Kind

EDGES = (32767, 32768, -32768, -32769, 65535, 65536)
COMMON = frozenset((0, 1, 2, 3, -1, 4, 7, 8, 0xFF, 0x7F, 0x80, 100))
TELLING = frozenset(
    (
        arm.ARM_INS_CMP, arm.ARM_INS_CMN, arm.ARM_INS_SUB, arm.ARM_INS_RSB, arm.ARM_INS_TST, arm.ARM_INS_AND, arm.ARM_INS_ADD,
        arm.ARM_INS_SBC, arm.ARM_INS_RSC, arm.ARM_INS_BIC, arm.ARM_INS_TEQ,
    )
)
UNTELLING = frozenset((arm.ARM_REG_SP, arm.ARM_REG_PC))
LARGEST_CONSTANT = 70_000
MOST_CELLS = 64
MOST_TABLE = 256
WIDENED, REPEATED, BROKEN, RAISED = 0.08, 0.08, 0.75, 0.04
SPARE, FROM_TABLES = 4, 0.25
WORD = (1 << 32) - 1
HALVES = frozenset((1, 2))
MEMORY, MEMORY_END = 0x02000000, 0x02400000
MOST_ALIKE = 60
WIDE = (1 << 64) - 1
SIGN = 1 << 63


def _told_by(instructions: Iterable[Instruction]) -> set[int]:
    found = set()
    for raw in (instruction.raw for instruction in instructions):
        if raw.id not in TELLING or any(each.type == arm.ARM_OP_REG and each.reg in UNTELLING for each in raw.operands):
            continue
        for value in (each.imm for each in raw.operands if each.type == arm.ARM_OP_IMM):
            if abs(value) < LARGEST_CONSTANT:
                found |= {value - 1, value, value + 1, -value}
    return found


def constants_of(subject: Subject) -> tuple[int, ...]:
    found = COMMON | _told_by(subject.code.instructions.values())
    for jump in subject.code.jumps.values():
        found |= set(range(jump.lowest - 1, jump.lowest + min(jump.cases, MOST_TABLE) + 1))
    for value in subject.code.literals.values():
        if value < 0x10000:
            found |= {value - 1, value, value + 1}
    return tuple(sorted(found | _told_by(subject.mine.instructions.values()) | subject.mine.values.constants))


def wides_of(subject: Subject) -> tuple[int, ...]:
    found = subject.wides | subject.mine.values.wides
    return tuple(sorted({each & WIDE for value in found for each in (value - 1, value, value + 1, value ^ SIGN)}))


class Inputs:
    def __init__(self, subject: Subject, rng: random.Random) -> None:
        self.subject, self.rng = subject, rng
        self.constants, self.wides = constants_of(subject), wides_of(subject)
        self.written = tuple(sorted(subject.written))
        self.words = subject.layout.words
        self.tabled: tuple[int, ...] = ()
        self.admits_null: set[int] = set()
        sites = sum(each.raw.id in CALLS for each in subject.code.instructions.values())
        self.asked = sites if sites > ANSWERS else 0
        game, module = subject.bench.game, subject.function.module
        self.images = [
            (extent.start, extent.start + extent.size) for name in {"arm9", module} for extent in (game.module(name).extent,)
        ]

    def value(self, word: int) -> int:
        kind = self.words[word] if word < len(self.words) else WORD_KIND
        rng = self.rng
        if word >= len(self.words):
            return rng.getrandbits(32)
        if kind.form == "pointer":
            if word in self.admits_null and rng.random() < 0.15:
                return 0
            return rng.choice(POINTERS) + (kind.size if kind.size in HALVES and rng.random() < 0.25 else 0)
        return self._number(kind)

    def constant(self) -> int:
        if self.subject.drawn and self.rng.random() < FROM_TABLES:
            left = [value for value in self.subject.pending.values() if value is not None]
            return self.rng.choice(left or self._drawn())
        return self.rng.choice(self.written if self.written and self.rng.random() < 0.5 else self.constants)

    def _drawn(self) -> tuple[int, ...]:
        if len(self.tabled) != len(self.subject.drawn):
            self.tabled = tuple(sorted(self.subject.drawn))
        return self.tabled

    def _number(self, kind: Kind) -> int:
        rng, draw = self.rng, self.rng.random()
        if draw < 0.55:
            value = rng.randrange(8)
        elif draw < 0.8:
            value = self.constant()
        elif draw < 0.92:
            value = rng.randrange(256)
        elif draw < 0.96:
            value = rng.choice((rng.choice(EDGES), rng.choice((kind.low, kind.high)), 1 << rng.randrange(kind.high.bit_length())))
        else:
            value = rng.randint(kind.low, kind.high)
        return value & WORD if kind.high == WORD else min(max(value, kind.low), kind.high)

    def answer(self) -> int:
        rng, draw = self.rng, self.rng.random()
        if draw < 0.4:
            return rng.randrange(16)
        if draw < 0.75:
            return self.constant()
        if draw < 0.85:
            return rng.randrange(1024)
        if draw < 0.9:
            return -rng.randrange(1, 1024)
        return rng.choice(EDGES) if draw < 0.95 else rng.getrandbits(32)

    def fill(self) -> bytes:
        rng, draw = self.rng, self.rng.random()
        if draw < 0.4:
            return b"".join((self.constant() & 0xFFFFFFFF).to_bytes(4, "little") for _ in range(FILL // 4))
        if draw < 0.7:
            return bytes(rng.choice((0, 1, 2, 3, 7, 255)) for _ in range(FILL))
        return rng.randbytes(FILL)

    def device(self) -> int:
        rng = self.rng
        return rng.choice((0, 0xFFFFFFFF, 1 << rng.randrange(32), rng.getrandbits(32)))

    def fresh(self) -> Case:
        spare = REGISTERS + max(0, len(self.words) - REGISTERS) + SPARE
        words = tuple(self.value(word) for word in range(spare))
        return Case(
            words[:REGISTERS],
            words[REGISTERS:],
            tuple(self.answer() for _ in range(ANSWERS)),
            tuple(self.fill() for _ in range(FILLS)),
            tuple(self.device() for _ in range(DEVICES)),
            self.rng.choice((0, 0xA5, 0xFF)),
            self.rng.random() < 0.5,
        )

    def mutated(self, case: Case, cells: list[tuple[int, int]], fresh: list[tuple[int, int]]) -> Case:
        for _ in range(self.rng.choice((1, 1, 2, 3, 5))):
            case = self._mutated_once(case, fresh if fresh and self.rng.random() < 0.5 else cells)
        return case

    def _widened(self, case: Case, cells: list[tuple[int, int]]) -> Case:
        rng, value = self.rng, self.rng.choice(self.wides)
        halves = value & WORD, value >> 32
        words = [rank for rank, kind in enumerate(self.words) if kind.form == "low half"]
        known = {address for address, size in cells if size == 4 and not self.is_fixed(address)}
        starts = sorted(address for address in known if address + 4 in known)
        place = rng.choice(("answers", "fill", *(("words",) if words else ()), *(("cells",) if starts else ())))
        if place == "words":
            whole, at = (*case.registers, *case.stack), rng.choice(words)
            whole = (*whole[:at], *halves, *whole[at + 2 :])
            return replace(case, registers=whole[:REGISTERS], stack=whole[REGISTERS:])
        if place == "cells":
            at = rng.choice(starts)
            return with_cell(with_cell(case, (at, halves[0], 4)), (at + 4, halves[1], 4))
        if place == "answers":
            at = rng.randrange(ANSWERS - 1)
            return replace(case, answers=(*case.answers[:at], *halves, *case.answers[at + 2 :]))
        rank, at = rng.randrange(FILLS), 8 * rng.randrange(FILL // 8)
        fill = case.fills[rank]
        return replace(case, fills=_with(case.fills, rank, fill[:at] + value.to_bytes(8, "little") + fill[at + 8 :]))

    def note_calls(self, calls: list[Call]) -> None:
        if len(calls) > min(ANSWERS, len({each.site for each in calls})):
            self.asked = max(self.asked, len(calls))

    def _repeated(self, case: Case) -> Case:
        rng = self.rng
        value = rng.choice((0, 1, rng.choice(case.answers), self.answer()))
        answers = (value,) * ANSWERS
        if rng.random() < BROKEN:
            answers = with_answer(answers, rng.randrange(max(ANSWERS, self.asked)), rng.choice((0, 1, self.answer())))
        return replace(case, answers=answers)

    def _raised(self, case: Case, cells: list[tuple[int, int]]) -> Case:
        rng = self.rng
        by = 1 << rng.randrange(8, 32)
        words = [rank for rank, kind in enumerate(self.words) if kind.form != "pointer"]
        free = [address for address, size in cells if size == 4 and not self.is_fixed(address)]
        place = rng.choice(("answers", *(("words",) if words else ()), *(("cells", "cells") if free else ())))
        if place == "answers":
            at = rng.randrange(len(case.answers))
            return replace(case, answers=with_answer(case.answers, at, case.answers[at] ^ by))
        if place == "words":
            whole, at = (*case.registers, *case.stack), rng.choice(words)
            value = whole[at] & WORD ^ by
            whole = _with(whole, at, value) if value <= self.words[at].high else whole
            return replace(case, registers=whole[:REGISTERS], stack=whole[REGISTERS:])
        at = rng.choice(free)
        told = {address: value for address, value, size in case.memory if size == 4}
        held = told[at] if at in told else self.subject.original.pristine(at, 4)
        return case if MEMORY <= held < MEMORY_END else with_cell(case, (at, held & WORD ^ by, 4))

    def _mutated_once(self, case: Case, cells: list[tuple[int, int]]) -> Case:
        if self.rng.random() < RAISED:
            return self._raised(case, cells)
        if self.wides and self.rng.random() < WIDENED:
            return self._widened(case, cells)
        if self.asked and self.rng.random() < REPEATED:
            return self._repeated(case)
        rng, draw = self.rng, self.rng.random()
        if draw < 0.25 and self.words:
            word = rng.randrange(len(self.words))
            if word < REGISTERS:
                return replace(case, registers=_with(case.registers, word, self.value(word)))
            return replace(case, stack=_with(case.stack, word - REGISTERS, self.value(word)))
        if draw < 0.42:
            return replace(case, answers=with_answer(case.answers, rng.randrange(max(ANSWERS, self.asked)), self.answer()))
        if draw < 0.45:
            return replace(case, fills=_with(case.fills, rng.randrange(FILLS), self.fill()))
        if draw < 0.47:
            return replace(case, devices=_with(case.devices, rng.randrange(DEVICES), self.device()))
        if not cells:
            return case
        cell = self.cell(*rng.choice(cells))
        return case if cell is None else with_cell(case, cell)

    def is_fixed(self, address: int) -> bool:
        return self.subject.through and any(low <= address < high for low, high in self.images)

    def cell(self, address: int, size: int) -> Cell | None:
        rng, draw = self.rng, self.rng.random()
        if self.is_fixed(address):
            return None
        if size == 4:
            held = self.subject.original.pristine(address, 4)
            function = self.subject.callee(held & ~1) if held else None
            if function is not None:
                return address, rng.choice(self._alike(function)), size
            if address >= MEMORY and MEMORY <= held < MEMORY_END and (self.subject.through or rng.random() < 0.9):
                return None
            if MEMORY <= held < MEMORY_END and not held % 4:
                return address, self.constant() & -4, size
        if draw < 0.4:
            value = self.constant()
        elif draw < 0.6:
            value = rng.randrange(8)
        elif draw < 0.75:
            value = rng.getrandbits(8 * size)
        else:
            value = rng.choice(EDGES) if draw < 0.85 else 1 << rng.randrange(8 * size)
        return address, value, size

    @functools.cached_property
    def _kin(self) -> dict[int, list[int]]:
        return {}

    def _alike(self, function: Function) -> list[int]:
        if function.address not in self._kin:
            module = self.subject.bench.game.module(function.module)
            fits = (
                address
                for address, each in sorted(module.functions.items())
                if not each.is_thumb and address != self.subject.function.address and likely_words(each) <= likely_words(function)
            )
            self._kin[function.address] = [*(address for address, _ in zip(fits, range(MOST_ALIKE), strict=False)), function.address]
        return self._kin[function.address]


def _with(values: tuple, rank: int, value: object) -> tuple:
    return (*values[:rank], value, *values[rank + 1 :])


def with_cell(case: Case, cell: Cell) -> Case:
    kept = tuple(each for each in case.memory if each[0] != cell[0])
    return replace(case, memory=(*kept, cell)[-MOST_CELLS:])
