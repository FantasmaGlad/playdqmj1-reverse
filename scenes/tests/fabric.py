from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

from player.function import Function
from player.whole_rom import checksum

MAIN, FAST = 0x02000000, 0x01FF8000
ARM9_AT, ARM9_SIZE = 0x4000, 0x2000
FAST_SIZE, DATA_SIZE = 0x40, 0x20
OVERLAY_BASE, OVERLAY_SIZE, OVERLAY_ZEROED = 0x02184B40, 0x1800, 0x400
TABLE_AT, FILES_AT, OVERLAYS_AT = 0xC000, 0xC100, 0x10000
ARM7_AT, NAMES_AT, TITLE_AT = 0xC200, 0xC300, 0xC400
LAST_FILE_AT, LAST_FILE_SIZE = OVERLAYS_AT + 3 * 0x2000, 0x100
FUNCTION, OVERLAY_FUNCTION = MAIN + 0x100, OVERLAY_BASE + 0x1100
RANDOM, SCORE = MAIN + 0x100000, OVERLAY_BASE + OVERLAY_SIZE + 0x10
TICKS = MAIN + 0x1F00
PLACED, STUB, COUNTER = (FAST + FAST_SIZE + at for at in (0, 8, 40))
PLACED_TWO, STUB_TWO, COUNTER_TWO = PLACED + 48, STUB + 48, COUNTER + 48
ADDED_SIZE = 96
COUNT = struct.pack("<6I", 0xE92D0003, 0xE28F0014, 0xE5901000, 0xE2811001, 0xE5801000, 0xE8BD0003)
GOOD_CODE = bytes.fromhex("0100a0e31eff2fe1")
OTHER_CODE = bytes.fromhex("0200a0e31eff2fe1")


def jump(start: int, target: int) -> bytes:
    return struct.pack("<I", 0xEA000000 | (target - start - 8 >> 2 & 0xFFFFFF))


HOOK, HOOK_TWO = jump(FUNCTION, STUB), jump(OVERLAY_FUNCTION, STUB_TWO)


def filler(seed: int, size: int) -> bytes:
    return bytes((seed * 31 + 7 * k + (k >> 8)) & 0xFF for k in range(size))


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def program(fast: bytes) -> bytes:
    arm9 = bytearray(filler(1, ARM9_SIZE))
    arm9[FUNCTION - MAIN:FUNCTION - MAIN + 8] = GOOD_CODE
    arm9[TICKS - MAIN:TICKS - MAIN + 4] = bytes(4)
    listed = ARM9_SIZE + len(fast) + DATA_SIZE
    struct.pack_into("<3I", arm9, 0xB68, MAIN + listed, MAIN + listed + 24, MAIN + ARM9_SIZE)
    entries = struct.pack("<6I", FAST, len(fast), 0, 0x027E0000, DATA_SIZE, 0x20)
    return bytes(arm9) + fast + filler(3, DATA_SIZE) + entries


def seal(out: bytearray) -> bytearray:
    out[0x15E:0x160] = checksum(bytes(out[:0x15E])).to_bytes(2, "little")
    return out


def rom(fast: bytes = filler(2, FAST_SIZE), moved: int = 0) -> bytearray:
    end = LAST_FILE_AT + LAST_FILE_SIZE + moved
    out = bytearray(b"\xff" * (OVERLAYS_AT + 4 * 0x2000 + 0x400))
    out[:0x4000] = filler(4, 0x4000)
    arm9 = program(fast) + filler(5, 12)
    out[ARM9_AT:ARM9_AT + len(arm9)] = arm9
    out[TITLE_AT + moved:TITLE_AT + moved + 0x840] = b"\x01\0" + filler(6, 0x83E)
    out[ARM7_AT + moved:ARM7_AT + moved + 64] = filler(7, 64)
    out[NAMES_AT + moved:NAMES_AT + moved + 32] = filler(8, 32)
    struct.pack_into("<4I", out, 0x20, ARM9_AT, MAIN + 0x800, MAIN, len(arm9) - 12)
    struct.pack_into("<4I", out, 0x30, ARM7_AT + moved, 0x02380000, 0x02380000, 64)
    struct.pack_into("<2I", out, 0x40, NAMES_AT + moved, 32)
    struct.pack_into("<4I", out, 0x48, FILES_AT + moved, 32, TABLE_AT + moved, 96)
    struct.pack_into("<I", out, 0x68, TITLE_AT + moved)
    struct.pack_into("<I", out, 0x80, end)
    for index in range(4):
        at = OVERLAYS_AT + moved + index * 0x2000
        size = OVERLAY_SIZE if index < 3 else LAST_FILE_SIZE
        if index < 3:
            entry = index, OVERLAY_BASE, OVERLAY_SIZE, OVERLAY_ZEROED, 0, 0, index, 0
            struct.pack_into("<8I", out, TABLE_AT + moved + 32 * index, *entry)
        struct.pack_into("<2I", out, FILES_AT + moved + 8 * index, at, at + size)
        out[at:at + size] = filler(10 + index, size)
    at = OVERLAYS_AT + moved + 0x2000 + OVERLAY_FUNCTION - OVERLAY_BASE
    out[at:at + 8] = GOOD_CODE
    return seal(out)


def write(module: str, address: int, data: bytes) -> dict[str, str]:
    return {"module": module, "address": f"{address:#010x}", "bytes": data.hex()}


def function(
    module: str, address: int, name: str, placed: int, counter: int | None, written: bool = True,
    entry: int | None = None,
) -> dict[str, object]:
    counted = None if counter is None else f"{counter:#010x}"
    return {"module": module, "address": f"{address:#010x}", "name": name,
            "placed": f"{placed:#010x}", "entry": f"{address if entry is None else entry:#010x}",
            "counter": counted, "written": written}


def moved(module: str, entry: int) -> Function:
    return Function(module, OVERLAY_FUNCTION, "x", PLACED, entry, None, True)


def counted(code: bytes, placed: int) -> bytes:
    start = placed + len(code)
    return (code + COUNT + jump(start + len(COUNT), placed)).ljust(48, b"\0")


def built(
    code: bytes = GOOD_CODE, moved: int = 0x200, asleep: bool = False,
) -> tuple[bytes, dict[str, object]]:
    added = counted(GOOD_CODE, PLACED) + counted(code, PLACED_TWO)
    out = rom(filler(2, FAST_SIZE) + added, moved)
    out[ARM9_AT + 0x100:ARM9_AT + 0x104] = HOOK
    at = OVERLAYS_AT + moved + 0x2000 + OVERLAY_FUNCTION - OVERLAY_BASE
    out[at:at + 4] = HOOK_TWO
    if asleep:
        out[OVERLAYS_AT + moved:OVERLAYS_AT + moved + 8] = OTHER_CODE
    pointers = bytes(out[ARM9_AT + 0xB68:ARM9_AT + 0xB70])
    seal(out)
    listing = {
        "schema": 1, "rom": digest(rom()), "built": digest(out),
        "functions": [
            function("arm9", FUNCTION, "first", PLACED, COUNTER),
            function("overlay1", OVERLAY_FUNCTION, "second", PLACED_TWO, COUNTER_TWO),
        ],
        "writes": [
            write("arm9", FUNCTION, HOOK), write("arm9", MAIN + 0xB68, pointers),
            write("arm9-itcm", PLACED, added), write("overlay1", OVERLAY_FUNCTION, HOOK_TWO),
        ],
    }
    if asleep:
        still = function("overlay0", OVERLAY_BASE, "asleep", OVERLAY_BASE, None)
        listing["functions"].append(still)
        listing["writes"].append(write("overlay0", OVERLAY_BASE, OTHER_CODE))
    return bytes(out), listing


def facts(module: str, image: bytes, *functions: tuple[int, int, str]) -> dict[str, object]:
    return {
        "schema": 1, "module": module, "image": {"sha256": digest(image)},
        "functions": [{"address": f"{address:#010x}", "size": size, "mode": mode}
                      for address, size, mode in functions],
    }


def store_facts(directory: Path, told: dict[str, object]) -> None:
    path = directory / str(told["module"]) / "facts.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(told))


def scene(name: str = "made-up", **changes: object) -> dict[str, object]:
    kept = {
        "schema": 1, "name": name, "rom": digest(rom()),
        "start": {"kind": "state", "sha256": digest(state())},
        "steps": [{"repeat": 3, "steps": [{"press": ["a"], "frames": 2, "record": True},
                                          {"touch": [4, 5], "frames": 3, "record": True}]}],
        "objects": [{"name": "random", "module": "arm9",
                     "address": f"{RANDOM:#010x}", "bytes": 4},
                    {"name": "score", "module": "overlay1",
                     "address": f"{SCORE:#010x}", "bytes": 4}],
        "reaches": [{"module": "arm9", "address": f"{FUNCTION:#010x}"},
                    {"module": "overlay1", "address": f"{OVERLAY_FUNCTION:#010x}"}],
        "exclusions": [], "expected": ["0" * 64] * 6,
    }
    return {key: value for key, value in (kept | changes).items() if value is not None}


def state() -> bytes:
    return b"made up state\n" + bytes(1024)


class Workbench:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.rom = directory / "game.nds"
        self.rom.write_bytes(rom())
        self.map = directory / "map"
        fast = filler(2, FAST_SIZE)
        images = {"arm9": program(fast)[:ARM9_SIZE], "arm9-itcm": fast}
        for index in range(3):
            at = OVERLAYS_AT + index * 0x2000
            images[f"overlay{index}"] = bytes(rom()[at:at + OVERLAY_SIZE])
        known = {"arm9": FUNCTION, "overlay0": OVERLAY_BASE, "overlay1": OVERLAY_FUNCTION}
        for module, image in images.items():
            functions = [(known[module], 8, "arm")] if module in known else []
            store_facts(self.map, facts(module, image, *functions))

    def store(self, document: dict[str, object], name: str | None = None) -> Path:
        path = self.directory / f"{name or document['name']}.json"
        path.write_text(json.dumps(document))
        return path

    def build(
        self, code: bytes = GOOD_CODE, listing: dict[str, object] | None = None,
        asleep: bool = False,
    ) -> Path:
        data, told = built(code, asleep=asleep)
        path = self.directory / "built.nds"
        path.write_bytes(data)
        path.with_suffix(".json").write_text(json.dumps(told | (listing or {})))
        return path
