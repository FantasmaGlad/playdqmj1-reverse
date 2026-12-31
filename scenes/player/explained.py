from __future__ import annotations

import struct
from bisect import bisect_left
from collections.abc import Iterator
from dataclasses import dataclass, field
from itertools import pairwise

from player.atlas import THUMB
from player.cartridge import AUTOLOAD_POINTERS
from player.entry import THUMB_NOTHING, destination, home, way
from player.errors import Refused
from player.memory import ARM9, ITCM, MAIN, PLACES, Span
from player.moved import BRANCH, Moves
from player.reach import reached_from_fast_code, starts

TRAP = 0xE7FFDEFF
GROWN = (MAIN.base + AUTOLOAD_POINTERS, MAIN.base + AUTOLOAD_POINTERS + 4)
UNEXPLAINED = "is changed and nothing listed explains it"
STALE = "still leads to the old place of a function"
ASTRAY = "calls what is not the start of a function"
CALL = 0xEB
DATA, CODE, GIVEN_UP = range(3)
LONG_CALL, TO_THUMB, TO_ARM = 0b11110, 0b11111, 0b11101


def _words(image: bytes) -> tuple[int, ...]:
    whole = image.ljust(len(image) + 3 & ~3, b"\0")
    return struct.unpack(f"<{len(whole) // 4}I", whole)


def _calls(code: bytes, start: int) -> Iterator[tuple[int, int]]:
    halves = struct.unpack(f"<{len(code) // 2}H", code[:len(code) & ~1])
    for k, (high, low) in enumerate(pairwise(halves)):
        if high >> 11 != LONG_CALL or low >> 11 not in (TO_THUMB, TO_ARM):
            continue
        away = (high & 0x7FF) - (0x800 if high & 0x400 else 0) << 12 | (low & 0x7FF) << 1
        address = start + 2 * k
        target = address + 4 + away
        yield address, target | 1 if low >> 11 == TO_THUMB else target & ~3


@dataclass
class Stretch:
    module: str
    first: int
    words: list[int] = field(default_factory=list)
    odd: int | None = None

    @property
    def end(self) -> int:
        return self.first + 4 * len(self.words)

    def names(self) -> set[int]:
        code = struct.pack(f"<{len(self.words)}I", *self.words)
        reached = {self.first + 4 * k: one for k, one in enumerate(self.words)}
        found = {one & ~1 for one in self.words}
        found |= {destination(one, at) for at, one in reached.items() if one >> 25 & 7 == BRANCH}
        found |= {target & ~1 for _, target in _calls(code, self.first)}
        return {one for one in found if not self.first <= one < self.end}


class Words:
    def __init__(self, moves: Moves) -> None:
        self.moves, self.original, self.built = moves, moves.original, moves.built
        self.claimed: set[tuple[str | None, int]] = set()
        self.written: set[tuple[str | None, int]] = set()
        ends = {(one.module, one.address + moves.size_of(one)) for one in moves.functions}
        begins = {(one.module, one.address) for one in moves.functions}
        self.ends = {(module, at & ~3) for module, at in ends if at % 4}
        self.begins = {(module, at & ~3) for module, at in begins if at % 4}
        self.edges = self.ends | self.begins
        self.calls: list[tuple[str, int, int]] = []
        self.stretches: list[Stretch] = []
        for one in moves.functions:
            places = [
                place for pointer in (one.entry, one.address, one.address | 1)
                for place in way(self.built, one, pointer) or ()
            ]
            if one.written:
                self.written.add((home(self.built, one.module, one.placed & ~3), one.placed & ~3))
            else:
                places += range(one.placed, one.placed + moves.size_of(one), 4)
            self.claimed.update((home(self.built, one.module, place), place) for place in places)

    def check(self) -> tuple[Span, ...]:
        numbers: list[Span] = []
        for module in PLACES:
            base = self.original.base_of(module)
            before, after = (_words(one.images[module]) for one in (self.original, self.built))
            roles = self._roles(module, len(before))
            for k, role in enumerate(roles):
                if role != GIVEN_UP:
                    self._check_kept(module, base + 4 * k, role, before[k], after[k])
                    if self.moves.undecided(module, before[k]):
                        numbers.append(Span(module, base + 4 * k, 4))
            self._check_thumb_calls(module)
            self._collect_calls(module, roles, before, after)
            added = 0 if self.written else len(after) - len(before)
            self._give_up(module, roles + bytes([GIVEN_UP]) * added, before + (0,) * added, after)
        self._check_given_up()
        self._check_calls()
        return tuple(numbers)

    def _refuse(self, module: str, address: int, reason: str) -> Refused:
        return Refused(f"{self.built.path}: {module} {address:#010x} {reason}")

    def _roles(self, module: str, count: int) -> bytearray:
        roles, base = bytearray(count), self.original.base_of(module)
        for address, body in self.moves.bodies.get(module, {}).items():
            listed = (module, address) in self.moves.listed
            if listed or body.mode != THUMB:
                first, last = address - base + 3 >> 2, address - base + body.size >> 2
                roles[first:last] = bytes([GIVEN_UP if listed else CODE]) * (last - first)
        return roles

    def _cut(self, module: str, address: int, before: int, after: int) -> bool:
        ends = {before & 0xFFFF} | ({TRAP & 0xFFFF} if (module, address) in self.ends else set())
        begins = {before >> 16} | ({THUMB_NOTHING} if (module, address) in self.begins else set())
        return after & 0xFFFF in ends and after >> 16 in begins

    def _check_kept(self, module: str, address: int, role: int, before: int, after: int) -> None:
        if role == CODE:
            stands = self.moves.stands(module, address, address)
        elif module == ARM9 and address in GROWN:
            shorter, longer = (len(one.images[ITCM]) for one in (self.original, self.built))
            stands = after - before == longer - shorter
        elif (module, address) in self.edges:
            stands = self._cut(module, address, before, after)
        else:
            stands = after in self.moves.places(module, before, direct=False)
        if not stands:
            raise self._refuse(module, address, STALE if before == after else UNEXPLAINED)

    def _check_thumb_calls(self, module: str) -> None:
        for start, body in self.moves.bodies.get(module, {}).items():
            if body.mode != THUMB or (module, start) in self.moves.listed:
                continue
            code = self.original.image_at(Span(module, start, body.size))
            for address, target in _calls(code, start):
                stays = target in self.moves.places(module, target)
                if not stays or self.moves.undecided(module, target):
                    raise self._refuse(module, address, STALE)

    def _collect_calls(
        self, module: str, roles: bytes, before: tuple[int, ...], after: tuple[int, ...]
    ) -> None:
        base = self.original.base_of(module)
        for k, code in enumerate(after):
            changed = k >= len(roles) or roles[k] == GIVEN_UP and before[k] != code
            at = base + 4 * k
            if code >> 24 == CALL and changed and (module, at) not in self.claimed:
                self.calls.append((module, at, destination(code, at)))

    def _check_calls(self) -> None:
        arrivals = {place & ~1 for one in self.moves.functions for place in (one.entry, one.placed)}
        spaces = [(one.first, one.end) for one in self.stretches if one.odd is not None]
        first = self.original.base_of(ITCM) + len(self.original.images[ITCM])
        spaces.append((first, first + len(self.built.images[ITCM])))
        for module, at, target in self.calls:
            known = target in arrivals or self.moves.reached(module, target)
            inside = any(start <= target < end for start, end in spaces)
            if self.moves.held(module, target) and not known and not inside:
                raise self._refuse(module, at, ASTRAY)

    def _give_up(
        self, module: str, roles: bytes, before: tuple[int, ...], after: tuple[int, ...]
    ) -> None:
        base, stretch = self.original.base_of(module), None
        for k, role in enumerate(roles):
            at = base + 4 * k
            if role != GIVEN_UP or (module, at) in self.claimed:
                stretch = None
                continue
            if stretch is None:
                stretch = Stretch(module, at)
                self.stretches.append(stretch)
            stretch.words.append(after[k])
            if stretch.odd is None and before[k] != after[k] != TRAP:
                stretch.odd = at

    def _check_given_up(self) -> None:
        changed = [one for one in self.stretches if one.odd is not None]
        named = sorted(set().union(*(one.names() for one in changed)))
        fast = self._named_by_fast_code(changed)
        for one in changed:
            index = bisect_left(named, one.first)
            called = index < len(named) and named[index] < one.end
            holds = any((one.module, at) in self.written for at in range(one.first, one.end, 4))
            if not called and not holds and one.first not in fast[one.module]:
                raise self._refuse(one.module, one.odd, UNEXPLAINED)

    def _named_by_fast_code(self, changed: list[Stretch]) -> dict[str, set[int]]:
        reached = reached_from_fast_code(self.original, self.built, self.moves.functions)
        arrivals = {place & ~1 for one in self.moves.functions for place in (one.entry, one.placed)}
        named: dict[str, set[int]] = {module: set() for module in PLACES}
        for one in changed:
            inside = [
                each for each in reached
                if each.names(one.module) and one.first <= each.target < one.end
            ]
            begins = arrivals | starts(one.first, one.words, TRAP) if inside else set()
            for each in inside:
                if each.target in begins:
                    named[one.module].add(one.first)
                elif each.called:
                    raise self._refuse(ITCM, each.at, ASTRAY)
        return named
