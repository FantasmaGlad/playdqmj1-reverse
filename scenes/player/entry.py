from __future__ import annotations

from player.cartridge import Cartridge
from player.function import Function
from player.memory import ARM9, ITCM, word

MOST_JUMPS = 4
COUNT = (0xE92D0003, 0xE28F0014, 0xE5901000, 0xE2811001, 0xE5801000, 0xE8BD0003)
COUNTER_AT = 32
PIPELINE = 8
JUMP, LOAD_PROGRAM = 0xEA, 0xE51FF004
THUMB_TO_ARM, THUMB_NOTHING = 0x4778, 0x46C0


def home(cartridge: Cartridge, module: str, address: int) -> str | None:
    for name in dict.fromkeys((module, ITCM, ARM9)):
        if 0 <= address - cartridge.base_of(name) <= len(cartridge.images[name]) - 4:
            return name
    return None


def code_word(cartridge: Cartridge, module: str, address: int) -> int | None:
    name = home(cartridge, module, address)
    if name is None:
        return None
    return word(cartridge.images[name], address - cartridge.base_of(name))


def _out_of_thumb(built: Cartridge, function: Function, address: int) -> int | None:
    code = []
    for at in range(address & ~3, (address & ~3) + 8, 4):
        both = code_word(built, function.module, at)
        if both is None:
            return None
        code += [both & 0xFFFF, both >> 16]
    code = code[address % 4 // 2:]
    skipped = int(address % 4 == 2)
    if code[:skipped + 2] != [THUMB_NOTHING] * skipped + [THUMB_TO_ARM, THUMB_NOTHING]:
        return None
    return address + 2 * skipped + 4


def destination(code: int, address: int) -> int:
    return address + PIPELINE + 4 * ((code & 0xFFFFFF) - (1 << 24 if code & 0x800000 else 0))


def _jump(built: Cartridge, function: Function, address: int) -> int | None:
    code = code_word(built, function.module, address)
    if code is None:
        return None
    if code == LOAD_PROGRAM:
        return code_word(built, function.module, address + 4)
    if code >> 24 != JUMP:
        return None
    return destination(code, address)


def _counts(built: Cartridge, function: Function, address: int) -> bool:
    if function.counter != address + COUNTER_AT:
        return False
    return all(
        code_word(built, function.module, address + 4 * k) == one for k, one in enumerate(COUNT)
    )


def way(built: Cartridge, function: Function, pointer: int | None) -> set[int] | None:
    passed: set[int] = set()
    counted = function.counter is None
    for _ in range(MOST_JUMPS):
        if pointer is None or pointer & ~1 == function.placed & ~1:
            break
        address = _out_of_thumb(built, function, pointer & ~1) if pointer & 1 else pointer
        if address is None or address % 4:
            return None
        passed.update(range((pointer & ~1) + 3 & ~3, address, 4))
        if _counts(built, function, address):
            passed.update(range(address, address + 4 * len(COUNT), 4))
            counted, address = True, address + 4 * len(COUNT)
        far = code_word(built, function.module, address) == LOAD_PROGRAM
        passed.update((address, address + 4) if far else (address,))
        pointer = _jump(built, function, address)
    arrived = counted and pointer is not None and pointer & ~1 == function.placed & ~1
    return passed if arrived else None
