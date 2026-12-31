from __future__ import annotations

from dataclasses import dataclass

from player.atlas import THUMB
from player.entry import PIPELINE, destination

ALWAYS, NEVER = 14, 15
BRANCH_ALWAYS = 0xEA
THUMB_PIPELINE = 4


def signed(value: int, bits: int) -> int:
    return value - (1 << bits) if value >> bits - 1 else value


@dataclass(frozen=True)
class Course:
    falls: bool
    beside: tuple[int, ...]


class Code:
    step = 0

    def __init__(self, start: int, code: bytes) -> None:
        self.start, self.code, self.end = start, code, start + len(code)

    def holds(self, address: int) -> bool:
        return self.start <= address < self.end

    def value(self, address: int, size: int) -> int:
        at = address - self.start
        return int.from_bytes(self.code[at:at + size], "little")

    def after(self, address: int) -> list[int]:
        raise NotImplementedError

    def reads(self, address: int) -> int | None:
        raise NotImplementedError

    def walk(self, first: int) -> set[int]:
        waiting, seen = [first], set()
        while waiting:
            address = waiting.pop()
            if address not in seen and self.start <= address <= self.end - self.step:
                seen.add(address)
                waiting += self.after(address)
        return seen

    def read(self) -> Course:
        seen = self.walk(self.start)
        falls = any(self.end in self.after(address) for address in seen)
        read = {self.reads(address) for address in seen} - {None}
        beside = tuple(sorted(one for one in read if not self.holds(one)))
        return Course(falls, beside)


class Arm(Code):
    step = 4

    def after(self, address: int) -> list[int]:
        code = self.value(address, 4)
        kept = [] if code >> 28 == ALWAYS else [address + 4]
        if code >> 24 & 15 == 0b1010:
            target = destination(code, address)
            return kept + ([target] if self.holds(target) else [])
        if code & 0x0FFFF010 == 0x008FF000:
            return [address + 4, *self._jumps(address + PIPELINE)]
        if code & 0x0FFFF010 == 0x079FF000:
            return [address + 4, *self._places(address + PIPELINE)]
        exchanges = code & 0x0FFFFFF0 == 0x012FFF10
        loads = code & 0x0C10F000 == 0x0410F000 or code & 0x0E108000 == 0x08108000
        moves = code & 0x0C00F000 == 0x0000F000 and code & 0x01800000 != 0x01000000
        multiplies = code & 0x0E000090 == 0x00000090
        return kept if exchanges or loads or moves and not multiplies else [address + 4]

    def _jumps(self, at: int) -> list[int]:
        found = [at]
        while at + 4 < self.end and self.value(at, 4) >> 24 == BRANCH_ALWAYS:
            at += 4
            found.append(at)
        return found

    def _places(self, at: int) -> list[int]:
        found = []
        while at + 4 <= self.end and self.holds(self.value(at, 4)):
            found.append(self.value(at, 4))
            at += 4
        return found

    def reads(self, address: int) -> int | None:
        code, pipeline = self.value(address, 4), address + PIPELINE
        if code >> 28 == NEVER:
            return None
        up = 1 if code & 1 << 23 else -1
        first, last = code >> 16 & 15 == 15, code & 15 == 15 and not code & 0x02000000
        if code >> 26 & 3 == 1:
            away = 0 if code & 0x02000000 else code & 0xFFF
            return pipeline + up * away if first else None
        if code >> 26 & 3 != 0:
            return None
        if code & 0x90 == 0x90 and not code & 0x02000000:
            halves = code & 0x60 and first
            away = code >> 4 & 0xF0 | code & 15 if code & 1 << 22 else 0
            return pipeline + up * away if halves else None
        kind = code >> 21 & 15
        if kind in (0b1000, 0b1001, 0b1010, 0b1011) and not code & 1 << 20:
            return None
        if kind in (0b1101, 0b1111):
            return pipeline if last else None
        if not first and not last:
            return None
        if first and code & 0x02000000 and kind in (0b0100, 0b0010):
            turn = code >> 7 & 30
            away = (code & 0xFF) >> turn | (code & 0xFF) << 32 - turn & 0xFFFFFFFF
            return pipeline + (away if kind == 0b0100 else -away)
        return pipeline


class Thumb(Code):
    step = 2

    def after(self, address: int) -> list[int]:
        code, after = self.value(address, 2), address + 2
        if code >> 12 == 0b1101 and code >> 8 & 15 < ALWAYS:
            return [after, *self._inside(address + THUMB_PIPELINE + 2 * signed(code & 0xFF, 8))]
        if code >> 11 == 0b11100:
            return self._inside(address + THUMB_PIPELINE + 2 * signed(code & 0x7FF, 11))
        if code & 0xFF87 in (0x4487, 0x4687):
            return self._switch(address)
        leaves = code & 0xFF80 == 0x4700 or code & 0xFF00 == 0xBD00
        return [] if leaves else [after]

    def _inside(self, target: int) -> list[int]:
        return [target] if self.holds(target) else []

    def _switch(self, address: int) -> list[int]:
        found, at = [], address + 2
        while at + 2 <= min([self.end, *found]):
            target = address + THUMB_PIPELINE + signed(self.value(at, 2), 16)
            if not at < target < self.end:
                break
            found.append(target)
            at += 2
        return found

    def reads(self, address: int) -> int | None:
        code, pipeline = self.value(address, 2), address + THUMB_PIPELINE
        if code >> 11 in (0b01001, 0b10100):
            return (pipeline & ~3) + 4 * (code & 0xFF)
        return pipeline if code & 0xFC78 == 0x4478 and code & 0xFF00 != 0x4700 else None


def course(mode: str, start: int, code: bytes) -> Course:
    return (Thumb if mode == THUMB else Arm)(start, code).read()
