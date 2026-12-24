from __future__ import annotations

import unittest
from typing import Any

from batching.cut import cut_of
from batching.folder import write_pages
from batching.listing import Images
from batching.page import Pages
from tests.needs import tools_only
from tests.sample import RETURN, Sample, call

START, ARM9, DATUM = 0x02184B40, 0x02000000, 0x02100000
HEADER = """u8 take(int a, int b);
int run(struct fighter *who, int slot, int rank);
extern struct fighter fighters[8];
"""
FULL = """\
run  overlay1 0x02184b48  76 bytes  level 1
receives r0, r1, stack0; r1 uncertain (system call); r7 read before it is set, which no prototype says; \
leaves word in r0, read by a caller: yes; r1 word, read by a caller: yes
DOUBTFUL: the map gives it no origin, it only stands between functions of the game
declared in include/game.h: int run(struct fighter *who, int slot, int rank);

CALLS
u8 take(int a, int b);  [arm9 0x02000000, 2 calls]
  receives r0, r1; leaves u8 in r0, read by a caller: yes; origin game
0x02190000: several overlays may answer, the map does not say which

MEMORY
fighters[0x1f8*]: +0x1dd u8 r, +0x4 s8 r, -0x4 8 w x2
  include/game.h: extern struct fighter fighters[8];
r0: +0x0 u32 r

CALLED by 2: known_02184b40 (overlay1 0x02184b40), known_02184b94 (overlay1 0x02184b94)
CALLED perhaps by 1: known_02000008 (arm9 0x02000008), whose overlay the map does not name

INSTRUCTIONS, > marks the target of a branch
 02184b48 push {r4, lr}
 02184b4c ldr r4, [pc, #60]  ; =0x2100000 fighters
 02184b50 ldrb r0, [r4, #477]  ; fighters[0x1f8*]+0x1dd u8 r
 02184b54 ldrsb r1, [r4, #4]  ; fighters[0x1f8*]+0x4 s8 r
 02184b58 strb r0, [r4, #-4]  ; fighters[0x1f8*]-0x4 8 w, fighters[0x1f8*]-0x4 8 w
 02184b5c cmp r0, #2
 02184b60 addls pc, pc, r0, lsl #2  ; 3 cases from 0
  their code: 02184b74 02184b7c 02184b84
 02184b64 b 0x2184b84
>02184b74 bl 0x2000000  ; take
 02184b78 b 0x2184b84
>02184b7c bl 0x2000000  ; take
 02184b80 bl 0x2190000  ; unknown overlay
>02184b84 pop {r4, lr}
 02184b88 bx lr
NEVER REACHED
0x02184b8c 4 bytes: padding

DRAFT of a decompiler, often wrong about parameters, widths and results: the instructions decide
int run(void)
{
\treturn 1;
}
"""
FIRST = """\
first  overlay1 0x02184b40  16 bytes  level 1
receives nothing; leaves word in r0, read by a caller: no
Known.

CALLS
u8 take(int a, int b);  [arm9 0x02000000]
  receives nothing; leaves word in r0, read by a caller: no; origin game

MEMORY nothing outside the stack

REPEATED 3 times, first at overlay1 0x02184b40 first
function_1: function, in the first body at +0x0
address_1: address, in the first body at +0xc
function | function_1 | address_1
overlay1 0x02184b40 first | take (arm9 0x02000000) | fighters (arm9 0x02100000)
overlay1 0x02184b50 known_02184b50 | known_02000008 (arm9 0x02000008) | arm9_02100004 (arm9 0x02100004)
1 more in other batches

CALLED by nothing in the map: reached through a pointer or a table

INSTRUCTIONS, > marks the target of a branch
 02184b40 bl 0x2000000  ; take
 02184b44 ldr r0, [pc]  ; =0x2100000 fighters
 02184b48 bx lr

DRAFT none
"""
TWIN = """\
known_02184b50  overlay1 0x02184b50  16 bytes  level 1
receives nothing; leaves word in r0, read by a caller: no
Known.

CALLS
known_02000008: not declared in include/  [arm9 0x02000008]
  receives nothing; leaves word in r0, read by a caller: no; origin game; Known.

MEMORY nothing outside the stack

REPEATED 3 times, first at overlay1 0x02184b40 first
function_1: function, in the first body at +0x0
address_1: address, in the first body at +0xc
function | function_1 | address_1
overlay1 0x02184b40 first | take (arm9 0x02000000) | fighters (arm9 0x02100000)
overlay1 0x02184b50 known_02184b50 | known_02000008 (arm9 0x02000008) | arm9_02100004 (arm9 0x02100004)
1 more in other batches

CALLED by nothing in the map: reached through a pointer or a table

INSTRUCTIONS those of the first body
"""


def _access(at: int, offset: str, width: int, signed: bool | None, **more: Any) -> dict[str, Any]:
    base = {"kind": "fixed", "module": "arm9", "address": f"{DATUM:#010x}"}
    row = {"at": f"{at:#010x}", "base": base, "steps": [504], "offset": offset, "width": width, "signed": signed}
    return {**row, "write": signed is None and width < 4, **more}


@tools_only
class WholePages(unittest.TestCase):
    maxDiff = None

    def setUp(self) -> None:
        self.sample = Sample(self)

    def pages(self, symbols: dict[str, list[tuple[str, int]]], files: dict[str, str]) -> dict[str, str]:
        tree = self.sample.plant_tree(symbols, {"include/game.h": HEADER, **files})
        cut, folder = cut_of(tree.game, self.sample.pilot), self.sample.root / "read"
        batch = cut.batch(f"overlay1-{START:#010x}")
        pages = Pages(tree.game, cut, tree, self.sample.tree / "code")
        write_pages(folder, cut, batch, pages, Images(self.sample.images, tree.game), True)
        return {path.name: path.read_text() for path in folder.iterdir()}

    def test_a_page_says_all_that_the_map_knows(self) -> None:
        sample, at = self.sample, START + 8
        take = sample.function("arm9", ARM9, flow={"arguments": ["r0", "r1"], "result": ["u8"], "result_read": "yes"})
        sample.function("arm9", ARM9 + 8, calls=[(None, at)])
        sample.function("overlay1", START, calls=[("overlay1", at)])
        words = [
            0xE92D4010, 0xE59F403C, 0xE5D401DD, 0xE1D410D4, 0xE5440004, 0xE3500002, 0x908FF100, 0xEA000006, 0xEA000001, 0xEA000002, 0xEA000003,
            call(at + 44, ARM9), 0xEA000001, call(at + 52, ARM9), call(at + 56, 0x02190000), 0xE8BD4010, RETURN, 0, DATUM,
        ]
        accesses = [
            _access(at + 8, "0x1dd", 1, False), _access(at + 12, "0x4", 1, True), _access(at + 16, "-0x4", 1, None),
            _access(at + 16, "-0x4", 1, None), _access(at + 72, "0x0", 4, None, base={"kind": "argument", "argument": "r0"}, steps=[]),
        ]
        flow = {
            "arguments": ["r0", "r1"], "stack_arguments": [0], "uncertain_arguments": [{"argument": "r1", "reason": "system call"}],
            "unusual_registers": ["r7"], "result_read": "yes", "result_high": ["word"], "result_high_read": "yes",
            "jumps": [{"address": f"{at + 24:#010x}", "cases": 3, "first": f"{at + 32:#010x}", "lowest": 0}],
            "unreached": [{"address": f"{at + 68:#010x}", "size": 4, "name": "padding"}],
        }
        calls = [take, take, (None, 0x02190000)]
        sample.function("overlay1", at, origin="unknown", words=words, calls=calls, accesses=accesses, flow=flow)
        sample.function("overlay1", at + 76, calls=[("overlay1", at)])
        draft = "#pragma x\n\nint run(void)\n{\n  return 1;\n}\n"
        found = self.pages({"arm9": [("take", ARM9), ("fighters", DATUM)], "overlay1": [("run", at)]}, {f"code/overlay1/{at:#010x}.c": draft})
        self.assertEqual(found[f"overlay1-{at:#010x}.txt"], FULL)

    def test_a_twin_gives_its_own_values_and_leaves_the_code_to_the_first(self) -> None:
        sample = self.sample
        targets = [sample.function("arm9", ARM9 + 8 * rank) for rank in range(2)]
        for rank, (module, at) in enumerate((("overlay1", START), ("overlay1", START + 16), ("overlay2", START))):
            target = targets[rank % 2]
            words = [call(at, target[1]), 0xE59F0000, RETURN, DATUM + 4 * rank]
            reads = [{"module": "arm9", "address": f"{DATUM + 4 * rank:#010x}"}]
            sample.function(module, at, words=words, calls=[target], body="same", **{"reads" if rank else "writes": reads})
        found = self.pages({"arm9": [("take", ARM9), ("fighters", DATUM)], "overlay1": [("first", START)]}, {})
        self.assertEqual(found[f"overlay1-{START:#010x}.txt"], FIRST)
        self.assertEqual(found[f"overlay1-{START + 16:#010x}.txt"], TWIN)
