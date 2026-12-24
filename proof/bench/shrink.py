from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn import arm_const as names

from bench.case import Case
from bench.judge import PLANS, REAL
from bench.machine import Processor
from bench.search import Budget, Search, again
from bench.session import Session
from bench.subject import Subject

MOST_BYTES = 4


@dataclass(frozen=True)
class Touch:
    side: str
    at: int
    address: int
    size: int
    value: int


def _simpler(case: Case) -> Iterator[Case]:
    for rank in range(len(case.memory)):
        yield replace(case, memory=case.memory[:rank] + case.memory[rank + 1 :])
    for rank in case.storm:
        yield replace(case, storm={each: cells for each, cells in case.storm.items() if each != rank})
    for name in ("answers", "stack", "devices", "registers"):
        values = getattr(case, name)
        for rank, value in enumerate(values):
            if value:
                yield replace(case, **{name: (*values[:rank], 0, *values[rank + 1 :])})
    for rank, fill in enumerate(case.fills):
        if any(fill):
            yield replace(case, fills=(*case.fills[:rank], bytes(len(fill)), *case.fills[rank + 1 :]))
    if case.poison:
        yield replace(case, poison=0)
    if case.is_lowered:
        yield replace(case, is_lowered=False)


def smallest(subject: Subject, case: Case) -> Case:
    is_smaller = True
    while is_smaller:
        is_smaller = False
        for simpler in _simpler(case):
            if subject.compare(simpler).difference:
                case, is_smaller = simpler, True
                break
    return case


def _listen(side: str, processor: Processor, reads: list[Touch], writes: list[Touch]) -> None:
    def note(kept: list[Touch]) -> object:
        def on(uc: object, _access: int, address: int, size: int, value: int, _data: object) -> None:
            kept.append(Touch(side, processor.uc.reg_read(names.UC_ARM_REG_PC), address, size, value & (1 << 8 * size) - 1))

        return on

    processor.hook(UC_HOOK_MEM_READ, note(reads))
    processor.hook(UC_HOOK_MEM_WRITE, note(writes))


class Shrinker:
    def __init__(self, session: Session) -> None:
        self.session = session

    def run(self, name: str) -> list[str]:
        choice = self.session.choice
        mode = choice.mode[0]
        plan = PLANS[mode]
        subject = self.session.judge(name).subject(name, mode, tuple(choice.stop_at))
        budget = Budget(choice.cases or plan.budget.cases, choice.seconds or 200.0, plan.budget.work if mode == REAL else 0)
        found = Search(subject, choice.seed or plan.seeds[0], stop_at_first=True).run(budget)
        if not found.differences:
            return []
        case = smallest(subject, found.differences[0][1])
        return [f"{name}: {again(subject, case) or 'the smallest case is unstable'}", *self._told(subject, case)]

    @staticmethod
    def _told(subject: Subject, case: Case) -> Iterator[str]:
        subject.renew()
        reads: list[Touch] = []
        writes: list[Touch] = []
        _listen("original", subject.original, reads, writes)
        _listen("ours", subject.ours, reads, writes)
        verdict = subject.compare(case)
        yield f"registers {' '.join(f'{value & 0xFFFFFFFF:#x}' for value in case.registers)}"
        yield f"stack {case.stack} answers {case.answers} devices {case.devices}"
        for address, value, size in case.memory:
            readers = sorted({f"{each.at:#010x}" for each in reads if each.address == address and each.side == "original"})
            yield f"memory {address:#010x} {size} = {value & (1 << 8 * size) - 1:#x}, read at {' '.join(readers) or 'nowhere'}"
        for rank, cells in case.storm.items():
            yield f"after call {rank}: " + ", ".join(f"{address:#010x} {size} = {value:#x}" for address, value, size in cells)
        if verdict.ours is None:
            return
        apart = {address for address, _ in set(verdict.original.memory.items()) ^ set(verdict.ours.memory.items())}
        for address in sorted(apart)[:MOST_BYTES]:
            for each in [each for each in writes if each.address <= address < each.address + each.size][-6:]:
                yield f"{address:#010x} written by {each.side} at {each.at:#010x}: {each.value:#x}"

