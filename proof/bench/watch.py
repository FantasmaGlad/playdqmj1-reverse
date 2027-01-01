from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from capstone import arm
from unicorn import UC_HOOK_CODE, Uc
from unicorn import arm_const as names

from bench.above import Height
from bench.case import Case
from bench.decode import SIDES, TAKEN, Code, Impossible, Instruction
from bench.flags import ZERO, Flags, Operand, Setter, holds, signed
from bench.machine import Processor
from bench.objects import POINTERS
from bench.setting import is_device
from bench.turns import Fine

REGISTER = {getattr(arm, f"ARM_REG_R{rank}"): getattr(names, f"UC_ARM_REG_R{rank}") for rank in range(13)}
REGISTER |= {arm.ARM_REG_SP: names.UC_ARM_REG_SP, arm.ARM_REG_LR: names.UC_ARM_REG_LR, arm.ARM_REG_PC: names.UC_ARM_REG_PC}
HALVES = frozenset((arm.ARM_INS_SMULBB, arm.ARM_INS_SMLABB))
NARROWING = 16
NEAR = 2
MOST_TURNS = 32
MOST_PLACES = 8
NOUGHT = Operand(None)

type Seen = tuple


@dataclass
class Closest:
    distance: int
    turn: int
    case: Case


@dataclass(frozen=True)
class Goals:
    outcomes: frozenset[Seen]
    instructions: frozenset[int]
    equalities: frozenset[int]
    stores: frozenset[tuple[int, int]]


@dataclass
class Coverage:
    seen: set[Seen] = field(default_factory=set)
    blocks: set[tuple[int, int]] = field(default_factory=set)

    def executed(self, step: int) -> set[int]:
        return {at for start, size in self.blocks for at in range(start, start + size, step)}


def _rises(flags: Flags, live: set[int], equalities: set[int], infeasible: frozenset[Impossible], above: Mapping[int, Height]) -> set[Seen]:
    kept = (each for address, each in above.items() if address in live and (address in equalities or address not in flags.feeds))
    return {("above", each.at, name) for each in kept for name in each.told if (each.at, name) not in infeasible}


def goals_of(code: Code, flags: Flags, infeasible: frozenset[Impossible], fine: Mapping[int, Fine] = MappingProxyType({}), above: Mapping[int, Height] = MappingProxyType({})) -> Goals:
    live = code.reachable(infeasible)
    outcomes: set[Seen] = {("fine", address, name) for address, each in fine.items() if address in live for name in each.wanted.values()}
    for address, found in code.instructions.items():
        if found.is_conditional:
            outcomes |= {("outcome", address, side) for side in (True, False) if address in live and (address, SIDES[side]) not in infeasible}
        jump = code.jumps.get(address)
        if jump is not None:
            kept = (rank for rank in range(jump.cases) if (jump.first + 4 * rank, TAKEN) not in infeasible)
            outcomes |= {("case", address, rank) for rank in kept if address in live}
    equalities = {address for address in flags.equalities(code, infeasible) if address in live}
    outcomes |= _rises(flags, live, equalities, infeasible, above)
    stores = {(address, rank) for address, words in code.stores().items() if address in live for rank in range(words)}
    return Goals(frozenset(outcomes), frozenset(live), frozenset(equalities), frozenset(stores))


class Gauge:
    def __init__(self, processor: Processor, ahead: int) -> None:
        self.processor, self.ahead = processor, ahead
        self.closest: dict[int, Closest] = {}
        self.now: set[Seen] = set()
        self.distances: dict[int, list[int]] = {}
        self.nulls: set[int] = set()
        self.case: Case | None = None
        self.last = self.low = 0

    def begin(self, case: Case) -> None:
        self.now, self.case, self.distances = set(), case, {}
        self.last = self.low = 0
        self.nulls.clear()

    def _hook(self, call: Callable[..., object], address: int) -> None:
        self.processor.hook(UC_HOOK_CODE, call, address, address)

    def register(self, register: int) -> int:
        value = self.processor.uc.reg_read(REGISTER[register])
        return value + self.ahead if register == arm.ARM_REG_PC else value

    def measure(self, setter: Setter, flags: int) -> int:
        address, distance = setter.address, setter.distance(self.register, flags)
        low, self.low = self.low, distance & 0xFFFFFFFF
        if setter.is_chained:
            distance = (distance << 32) + low
        if setter.right == NOUGHT and setter.left.register is not None:
            self.note_null(self.register(setter.left.register))
        self.note(address, distance)
        return distance

    def note(self, address: int, distance: int) -> None:
        turns = self.distances.setdefault(address, [])
        if len(turns) < MOST_TURNS:
            turns.append(distance)
            kept = self.closest.get(address)
            if self.case is not None and (kept is None or abs(distance) < abs(kept.distance)):
                self.closest[address] = Closest(distance, len(turns) - 1, self.case)

    def note_null(self, value: int) -> None:
        if value & -4 in POINTERS:
            self.nulls.add(value)


class Watch(Gauge):
    def __init__(self, processor: Processor, code: Code, flags: Flags, fine: Mapping[int, Fine] = MappingProxyType({})) -> None:
        super().__init__(processor, 4 if code.function.is_thumb else 8)
        self.code, self.flags, self.fine = code, flags, fine
        for address in fine:
            self._hook(self._on_fine, address)
        self.coverage = Coverage()
        self.burst = (0, 0)
        self.place = 0
        self.own: dict[int, int] = {}
        self.calls = 0
        self.places: dict[int, dict[int, int]] = {}
        processor.on_load = self._on_load
        self.stores = code.stores()
        self.cuts = {address: cut for address, found in code.instructions.items() if (cut := self._cut(found))}
        for address, found in code.instructions.items():
            if found.is_conditional:
                self._hook(self._on_condition, address)
            if address in flags.feeds or address in flags.lows:
                self._hook(self._on_setter, address)
            if address in code.jumps:
                self._hook(self._on_jump, address)
            if address in self.cuts:
                self._hook(self._on_cut, address)
        if self.stores:
            processor.on_store = self._on_store

    @staticmethod
    def _cut(found: Instruction) -> tuple[int, ...]:
        raw = found.raw
        kept = [operand.reg for operand in raw.operands if operand.type == arm.ARM_OP_REG and operand.reg in REGISTER]
        if raw.id in HALVES:
            return tuple(kept[1:3])
        if raw.id == arm.ARM_INS_STRH:
            return tuple(kept[:1])
        if raw.id in (arm.ARM_INS_MOV, arm.ARM_INS_LSL) and len(raw.operands) >= 2:
            shift = raw.operands[1].shift
            last = raw.operands[-1]
            by = shift.value if shift.type == arm.ARM_SFT_LSL else last.imm if len(raw.operands) == 3 and last.type == arm.ARM_OP_IMM else 0
            return tuple(kept[1:2]) if by == NARROWING else ()
        return ()

    def begin(self, case: Case) -> None:
        super().begin(case)
        self.burst, self.place = (0, 0), 0
        self.own, self.calls = {}, 0

    def _on_condition(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        flags = uc.reg_read(names.UC_ARM_REG_CPSR)
        side = holds(self.code.instructions[address].condition, flags)
        self.now.add(("outcome", address, side))
        self.now.add(("outcome there", address, side, self.place))
        if self.last not in self.flags.setters:
            self.now.add(("near", self.last, 0 if flags & ZERO else 1))

    def _on_setter(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        flags = uc.reg_read(names.UC_ARM_REG_CPSR)
        found = self.code.instructions[address]
        if found.is_conditional and not holds(found.condition, flags):
            return
        self.last = address
        setter = self.flags.setters.get(address)
        if setter is None:
            if found.raw.id == arm.ARM_INS_MOV and found.raw.operands[1].reg in REGISTER:
                self.note_null(self.register(found.raw.operands[1].reg))
            return
        distance = self.measure(setter, flags)
        self.now.add(("near", address, max(-NEAR, min(NEAR, distance))))
        if address in self.flags.lows:
            self.now.add(("carry", address, setter.carries(self.register, flags)))

    def _on_jump(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        found, jump = self.code.instructions[address], self.code.jumps[address]
        if not holds(found.condition, uc.reg_read(names.UC_ARM_REG_CPSR)):
            return
        operand = found.raw.operands[-1]
        register = operand.mem.index if operand.type == arm.ARM_OP_MEM else operand.reg
        selected = self.register(register)
        self.now.add(("case", address, selected) if selected < jump.cases else ("beyond", address))
        self.now.add(("case there", address, min(selected, jump.cases), self.place))

    def _on_fine(self, uc: Uc, address: int, _size: int, _data: object) -> None:
        found = self.code.instructions[address]
        if not found.is_conditional or holds(found.condition, uc.reg_read(names.UC_ARM_REG_CPSR)):
            value = self.fine[address].value(self.register)
            self.now.add(("fine", address, self.fine[address].told(value)))
            self.note(-address, value)

    def _on_cut(self, _uc: Uc, address: int, _size: int, _data: object) -> None:
        for rank, register in enumerate(self.cuts[address]):
            value = signed(self.register(register))
            self.now.add(("cut", address, rank, -1 if value < -32768 else 0 if value < 32768 else 1 if value < 65536 else 2))

    def _on_load(self, address: int) -> None:
        at = self.processor.uc.reg_read(names.UC_ARM_REG_PC)
        if at in self.code.instructions:
            known = self.places.setdefault(at, {})
            if address not in known and len(known) < MOST_PLACES:
                known[address] = len(known)
            self.place = known.get(address, MOST_PLACES)

    def _is_repeated(self, address: int, size: int, value: int) -> bool:
        if self.calls != len(self.processor.sites):
            self.own, self.calls = {}, len(self.processor.sites)
        given = dict(enumerate(value.to_bytes(size, "little"), address))
        is_repeated = given.items() <= self.own.items()
        self.own |= given
        return is_repeated

    def _on_store(self, address: int, size: int, value: int) -> None:
        is_repeated = self._is_repeated(address, size, value)
        at = self.processor.uc.reg_read(names.UC_ARM_REG_PC)
        if at not in self.stores:
            return
        first, rank = self.burst
        rank = rank + 1 if first == at and rank + 1 < self.stores[at] else 0
        self.burst = at, rank
        if self.processor.owns(address):
            self.now.add(("frame", at, rank))
        elif is_device(address):
            self.now.add(("store", at, rank))
        else:
            same = int.from_bytes(self.processor.read(address, size), "little") == value
            self.now.add(("silent" if same else "store", at, rank))
            if same and not is_repeated:
                self.now.add(("lone", at, rank))

    def keep(self) -> bool:
        is_new = not self.now <= self.coverage.seen
        self.confirm(self.coverage)
        return is_new

    def confirm(self, coverage: Coverage) -> None:
        coverage.seen |= self.now
        coverage.blocks |= self.processor.blocks


def repeated_in(goals: Goals, seen: set[Seen]) -> set[tuple[int, int]]:
    return {each for each in goals.stores if ("silent", *each) in seen and not {("store", *each), ("lone", *each)} & seen}


def saved_slots(code: Code) -> frozenset[int]:
    return frozenset(saved_registers(code))


def saved_registers(code: Code) -> dict[int, tuple[int, int]]:
    found: dict[int, tuple[int, int]] = {}
    depth = 0
    for address in sorted(code.instructions):
        raw = code.instructions[address].raw
        if raw.id not in (arm.ARM_INS_PUSH, arm.ARM_INS_STMDB):
            break
        registers = [operand.reg for operand in raw.operands if operand.type == arm.ARM_OP_REG]
        if raw.id == arm.ARM_INS_STMDB:
            if registers[0] != arm.ARM_REG_SP:
                break
            registers = registers[1:]
        depth -= 4 * len(registers)
        arguments = range(arm.ARM_REG_R0, arm.ARM_REG_R3 + 1)
        found |= {depth + 4 * rank: (address, register) for rank, register in enumerate(registers) if register not in arguments}
    return found
