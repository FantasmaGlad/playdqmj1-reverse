from __future__ import annotations

from collections.abc import Callable, Collection, Iterator

from capstone import arm

from bench.decode import CALLS, LR, PC, Code, Instruction, read_in
from bench.early import ACCUMULATING
from bench.errors import Refused
from bench.gamemap import MODULES, OVERLAYS, Function, GameMap
from bench.layout import REGISTERS, rank_of
from bench.states import Images

ALIGNMENT = "stack slot"
WORD, SCALE = 4, 2
BYTES = 256
ARGUMENTS = tuple(getattr(arm, f"ARM_REG_R{rank}") for rank in range(REGISTERS))
ANSWERS = ARGUMENTS[:2]
ONLY_RETURNS = frozenset((bytes.fromhex("1eff2fe1"), bytes.fromhex("7047")))
RETURNS = frozenset((arm.ARM_INS_POP, arm.ARM_INS_LDM))


def uncertain_in(function: Function) -> set[int]:
    return {rank_of(argument) for argument, reason in function.flow.uncertain if reason != ALIGNMENT}


def likely_words(function: Function) -> int:
    return max(function.flow.words, 1 + max(uncertain_in(function), default=-1))


def _hands_on(found: Instruction, code: Code) -> bool:
    raw = found.raw
    if raw.id in CALLS or raw.id == arm.ARM_INS_SVC:
        return True
    if raw.id == arm.ARM_INS_BX:
        return raw.operands[0].reg != LR
    if raw.id == arm.ARM_INS_B:
        return raw.operands[0].imm & ~1 not in code.instructions
    return PC in raw.regs_access()[1] and raw.id not in RETURNS


def _walked(code: Code, start: int, registers: Collection[int]) -> Iterator[tuple[Instruction, set[int], set[int]]]:
    left: dict[int, set[int]] = {start: set(registers)}
    todo = [start]
    while todo:
        instruction = code.instructions[todo.pop()]
        held = left[instruction.address]
        reads, writes = read_in(instruction.raw), set(instruction.raw.regs_access()[1])
        if instruction.raw.id in ACCUMULATING:
            reads |= {operand.reg for operand in instruction.raw.operands[:2]}
        yield instruction, held, held & (set(ARGUMENTS) if _hands_on(instruction, code) else reads)
        after = held if instruction.is_conditional else set() if instruction.raw.id in CALLS else held - writes
        for target, _ in instruction.edges:
            if target in code.instructions and (target not in left or not after <= left[target]):
                left[target] = left.get(target, set()) | after
                todo.append(target)


def read_by(code: Code) -> set[int]:
    return {ARGUMENTS.index(register) for _, _, read in _walked(code, code.function.address, ARGUMENTS) for register in read}


def _leaves(found: Instruction) -> bool:
    return found.raw.id == arm.ARM_INS_BX or PC in found.raw.regs_access()[1]


def _is_answer_used(site: Instruction, code: Code, gives: bool) -> bool:
    after = site.address + site.size
    if after not in code.instructions:
        return True
    return any(read or gives and ARGUMENTS[0] in held and _leaves(found) for found, held, read in _walked(code, after, ANSWERS))


class Pointed:
    def __init__(self, game: GameMap, images: Images, code: Code) -> None:
        self.game, self.images, self.code = game, images, code
        self.module = code.function.module
        self.is_constant: Callable[[int, int], bool] = game.is_constant(self.module)
        self.entered = {target for each in code.instructions.values() for target, _ in each.edges if target != each.address + each.size}
        self.words: dict[int, dict[int, int]] = {}
        self.tables: list[tuple[int, int]] = []
        self.sites = [site for site in code.instructions.values() if site.raw.id in CALLS and site.raw.operands[0].type == arm.ARM_OP_REG]
        for site in self.sites:
            self._note(site)

    def is_idle(self, function: Function, gives: bool) -> bool:
        if function.flow.words or self.images.part(function.module, function.address, function.size) not in ONLY_RETURNS:
            return False
        return not any(_is_answer_used(site, self.code, gives) for site in self.sites)

    def _note(self, site: Instruction) -> None:
        base, most = self._place(site)
        held = self._held(base, most)
        targets = {word: self._function(word) for word in held if word}
        if not targets:
            return
        words = max(self._read(each) for each in targets.values())
        self.words[site.address + site.size] = {word & ~1: words for word in targets}
        self.tables.append((base, base + WORD * most))

    def holds(self, address: int) -> bool:
        return any(low <= address < high for low, high in self.tables)

    def _place(self, site: Instruction) -> tuple[int, int]:
        load = self._writer(site, site.raw.operands[0].reg)
        if load is None or load.raw.id != arm.ARM_INS_LDR or load.raw.writeback or load.raw.post_index:
            return 0, 0
        place = load.raw.operands[-1]
        base = self._literal(load, place.mem.base)
        if base is None:
            return 0, 0
        if not place.mem.index:
            return base + place.mem.disp, 1
        is_table = place.shift.type == arm.ARM_SFT_LSL and place.shift.value == SCALE and place.mem.scale > 0
        return base, self._ranks(load, place.mem.index) if is_table else 0

    def _writers(self, reader: Instruction, register: int) -> Iterator[Instruction]:
        at = reader
        while at.address not in self.entered:
            before = self.code.instructions.get(at.address - at.size)
            if before is None or before.raw.id in CALLS or all(target != at.address for target, _ in before.edges):
                return
            if register in before.raw.regs_access()[1]:
                yield before
            at = before

    def _writer(self, reader: Instruction, register: int) -> Instruction | None:
        found = next(self._writers(reader, register), None)
        return None if found is None or found.is_conditional else found

    def _ranks(self, load: Instruction, index: int) -> int:
        most = 0
        for found in self._writers(load, index):
            last = found.raw.operands[-1]
            if found.raw.id == arm.ARM_INS_LDRB:
                most = max(most, BYTES)
            elif found.raw.id == arm.ARM_INS_MOV and last.type == arm.ARM_OP_IMM or found.raw.id == arm.ARM_INS_AND and last.type == arm.ARM_OP_IMM:
                most = max(most, last.imm + 1)
            else:
                return 0
            if not found.is_conditional:
                return most if 0 < most <= BYTES else 0
        return 0

    def _literal(self, reader: Instruction, register: int) -> int | None:
        found = self._writer(reader, register)
        place = found.raw.operands[-1] if found is not None and found.raw.id == arm.ARM_INS_LDR else None
        if place is None or place.mem.base != PC or place.mem.index:
            return None
        return self.code.literals.get((found.address + (4 if self.code.function.is_thumb else 8) & ~3) + place.mem.disp)

    def _held(self, base: int, most: int) -> tuple[int, ...]:
        words = [self._word(base + WORD * rank) for rank in range(most)]
        if any(each is None or not self.is_constant(base + WORD * rank, WORD) for rank, each in enumerate(words)):
            return ()
        return tuple(each if each and self._function(each) is not None else 0 for each in words)

    def _modules(self) -> Iterator[str]:
        yield from (name for name in MODULES if name == self.module or name not in OVERLAYS)

    def _word(self, address: int) -> int | None:
        for name in self._modules():
            extent = self.game.module(name).extent
            if extent.start <= address <= extent.start + extent.size - WORD:
                return int.from_bytes(self.images.part(name, address, WORD), "little")
        return None

    def _function(self, word: int) -> Function | None:
        return next((found for name in self._modules() if (found := self.game.function((name, word & ~1))) is not None), None)

    def _read(self, function: Function) -> int:
        unsure = uncertain_in(function)
        if likely_words(function) == function.flow.words:
            return function.flow.words
        try:
            read = read_by(Code(function, self.images.part(function.module, function.address, function.size)))
        except Refused:
            return likely_words(function)
        return max(function.flow.words, 1 + max((rank for rank in unsure if rank >= REGISTERS or rank in read), default=-1))
