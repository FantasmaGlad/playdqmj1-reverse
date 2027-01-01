from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from bench.case import Access, Case, Outcome
from bench.machine import WORD
from bench.memory import Memory
from bench.setting import DEVICES, is_device

if TYPE_CHECKING:
    from bench.subject import Subject

REACH, STEP = 0x10000, 4


def _devices(outcome: Outcome) -> list[int]:
    return [each.address for each in outcome.events if isinstance(each, Access) and is_device(each.address)]


def _moved(value: int) -> int:
    held = value & WORD
    return held + STEP if any(low - REACH < held < high + REACH for low, high in DEVICES) else value


def _all_moved(values: tuple[int, ...]) -> tuple[int, ...]:
    return tuple(map(_moved, values))


def _with_moved_words(case: Case, memory: Memory) -> Case:
    cells = []
    for address in sorted({cell[0] & -4 for cell in case.memory}):
        held = memory.given(address, 4)
        if _moved(held) != held != memory.pristine(address, 4):
            cells.append((address, _moved(held), 4))
    fills = tuple(b"".join(_moved(int.from_bytes(fill[at : at + 4], "little")).to_bytes(4, "little") for at in range(0, len(fill), 4)) for fill in case.fills)
    storm = {rank: tuple((address, _moved(value) if size == 4 else value, size) for address, value, size in held) for rank, held in case.storm.items()}
    return replace(
        case, registers=_all_moved(case.registers), stack=_all_moved(case.stack), answers=_all_moved(case.answers), fills=fills,
        memory=(*case.memory, *cells), storm=storm,
    )


def is_astray(case: Case, outcome: Outcome, subject: Subject, is_ours: bool) -> bool:
    before = _devices(outcome)
    if not before:
        return False
    moved = _with_moved_words(case, subject.ours if is_ours else subject.original)
    if moved == case:
        return False
    play = subject.play_ours if is_ours else subject.play
    after = _devices(play(moved))
    if next((later == first + STEP for first, later in zip(before, after, strict=False) if first != later), False):
        return True
    play(case)
    return False
