from __future__ import annotations

from bisect import bisect_right
from pathlib import Path

from player.atlas import THUMB, bodies
from player.cartridge import Cartridge
from player.entry import code_word, destination
from player.errors import Refused
from player.flow import course
from player.function import Function
from player.memory import ARM9, ITCM, MODULES, OVERLAYS, Span

BRANCH, ALWAYS_THUMB = 5, 15


def _called(code: int, address: int) -> int:
    target = destination(code, address)
    return target + (code >> 23 & 2) | 1 if code >> 28 == ALWAYS_THUMB else target


class Moves:
    def __init__(
        self, original: Cartridge, built: Cartridge, functions: tuple[Function, ...], atlas: Path
    ) -> None:
        self.original, self.built, self.functions = original, built, functions
        self.bodies = {module: bodies(atlas, original, module) for module in MODULES}
        self._starts = {module: sorted(found) for module, found in self.bodies.items()}
        self.listed = {(one.module, one.address): one for one in functions}

    def check(self) -> None:
        for one in self.functions:
            body = self.bodies[one.module].get(one.address)
            if body is None:
                raise self._refuse(one, "is not in the map")
            if one.written:
                continue
            if body.mode == THUMB or body.size % 4:
                raise self._refuse(one, "is thumb code, which cannot be compared once moved")
            for at in range(0, body.size, 4):
                if not self.stands(one.module, one.address + at, one.placed + at):
                    reason = f"is not the original at {one.placed + at:#010x}"
                    raise self._refuse(one, reason)
        for module, found in self.bodies.items():
            for address in found:
                self._check_course(module, address)

    def _check_course(self, module: str, address: int) -> None:
        one, body = self.listed.get((module, address)), self.bodies[module][address]
        if one and one.written:
            return
        code = self.original.image_at(Span(module, address, body.size))
        found, after = course(body.mode, address, code), address + body.size
        following = self.listed.get((module, after))
        if one is None or one.placed == address:
            held = [self._holder(module, read) for read in found.beside]
            held += [following] if found.falls else []
            for other in held:
                if other and (other.written or other.placed != other.address):
                    reason = "is replaced or moved, and is read or entered without a branch by"
                    raise self._refuse(other, f"{reason} the function at {address:#010x}")
            return
        if found.beside:
            raise self._refuse(one, f"reads what is beside it, at {found.beside[0]:#010x}")
        together = following and not following.written
        if found.falls and not (together and following.placed == one.placed + body.size):
            raise self._refuse(one, f"runs into what follows it, at {after:#010x}, and moves alone")

    def size_of(self, one: Function) -> int:
        return self.bodies[one.module][one.address].size

    def _refuse(self, one: Function, reason: str) -> Refused:
        told = one.name if one.written else f"{one.name}, moved and not written,"
        return Refused(f"{self.built.path}: {told} {reason}")

    def _holder(self, module: str, target: int) -> Function | None:
        starts = self._starts.get(module, ())
        index = bisect_right(starts, target) - 1
        if index < 0 or target - starts[index] >= self.bodies[module][starts[index]].size:
            return None
        return self.listed.get((module, starts[index]))

    def _begins(self, module: str, target: int) -> bool:
        body = self.bodies[module].get(target & ~1)
        return body is not None and target & 1 == (body.mode == THUMB)

    def _within(self, module: str, target: int, direct: bool) -> set[int]:
        one = self._holder(module, target)
        if one is None:
            return {target}
        if self._begins(module, target):
            return {one.entry, one.placed} if direct and not target & 1 else {one.entry}
        return set() if one.written else {one.placed + target - one.address}

    def places(self, module: str, target: int, direct: bool = True) -> set[int]:
        for name in dict.fromkeys((module, ARM9, ITCM)):
            if self._holder(name, target):
                return self._within(name, target, direct)
        if module in OVERLAYS:
            return {target}
        named = [name for name in OVERLAYS if self._begins(name, target)]
        found = [self._within(name, target, direct) for name in named]
        return set.intersection(*found) if found else {target}

    def undecided(self, module: str, target: int) -> bool:
        if module in OVERLAYS or any(self._begins(name, target) for name in OVERLAYS):
            return False
        return any(self._holder(name, target) for name in OVERLAYS)

    def reached(self, module: str, target: int) -> bool:
        seen = (module, ARM9, ITCM) if module in OVERLAYS else MODULES
        kept = any(self._begins(name, target) for name in seen)
        return kept and target in self.places(module, target)

    def held(self, module: str, target: int) -> bool:
        seen = (module, ARM9, ITCM) if module in OVERLAYS else MODULES
        return any(
            0 <= target - self.original.base_of(name) < len(self.original.images[name])
            for name in seen
        )

    def stands(self, module: str, address: int, placed: int) -> bool:
        before = code_word(self.original, module, address)
        after = code_word(self.built, module, placed)
        if before is None or after is None:
            return False
        if before >> 25 & 7 == BRANCH:
            target = _called(before, address)
            if self.held(module, target):
                same = before >> 24 == after >> 24 and not self.undecided(module, target)
                return same and _called(after, placed) in self.places(module, target)
        return after in self.places(module, before)
