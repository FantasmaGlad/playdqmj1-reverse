from __future__ import annotations

import struct
from dataclasses import dataclass

from player.cartridge import Cartridge
from player.entry import destination
from player.flow import Arm
from player.function import Function
from player.memory import ARM9, ITCM

BRANCH, LOAD = 5, 1
LINKED = 0xEB


@dataclass(frozen=True)
class Reached:
    module: str
    at: int
    target: int
    called: bool

    def names(self, module: str) -> bool:
        return module in (self.module, ARM9, ITCM)


def _found(code: Arm, one: Function) -> list[Reached]:
    waiting, seen, found = [one.placed], set(), []
    while waiting:
        fresh = code.walk(waiting.pop()) - seen
        seen |= fresh
        for at in sorted(fresh):
            word = code.value(at, 4)
            read = code.reads(at) if word >> 26 & 3 == LOAD else None
            if word >> 25 & 7 == BRANCH:
                target = destination(word, at)
                if code.holds(target):
                    waiting += {target} - seen
                else:
                    found.append(Reached(one.module, at, target, word >> 24 == LINKED))
            elif read is not None and code.holds(read):
                found.append(Reached(one.module, at, code.value(read, 4) & ~1, False))
    return found


def reached_from_fast_code(
    original: Cartridge, built: Cartridge, functions: tuple[Function, ...]
) -> list[Reached]:
    size = len(original.images[ITCM])
    code = Arm(original.base_of(ITCM) + size, built.images[ITCM][size:])
    placed = [one for one in functions if one.written and code.holds(one.placed)]
    return [each for one in placed for each in _found(code, one)]


def starts(first: int, words: list[int], trap: int) -> set[int]:
    found, k = set(), 0
    whole = struct.pack(f"<{len(words)}I", *words)
    while k < len(words):
        if words[k] == trap:
            k += 1
            continue
        code = Arm(first + 4 * k, whole[4 * k:])
        found.add(code.start)
        seen = code.walk(code.start)
        read = {code.reads(at) for at in seen} - {None}
        last = max(seen | {at for at in read if code.holds(at)})
        k = (last - first >> 2) + 1
    return found
