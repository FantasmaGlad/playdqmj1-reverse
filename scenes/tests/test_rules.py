import struct
import unittest
from dataclasses import replace

from player.built import Built, Written
from player.cartridge import identify
from player.exclusion import (
    FILES, ROM, STACK, TAIL, Exclusion, Side, load_exclusions, reconciled,
)
from player.memory import REGIONS, Span
from player.rules import Rules, without_counters
from player.scene import EXCLUSIONS, load
from player.session import Checkpoint
from tests import fabric
from tests.test_documents import Bench

STACKS = 0x02078710, 0x027E3F7C
LOADED = "arm9", "arm9-itcm", "overlay1"
HEADER, LONGER = bytes(range(256)) * 2, bytes(reversed(range(256))) * 2


def words(*values):
    return struct.pack(f"<{len(values)}I", *values)


class ReconcileTest(unittest.TestCase):
    def kept(self, rule, mine, other, parameter=None):
        place = Span("arm9", 0x02100000, len(mine))
        one = Exclusion("x", place, rule, "Because.", parameter)
        return reconciled(one, Side(mine, HEADER, 0x1000), Side(other, LONGER, 0x1400))

    def test_a_stack_may_hold_anything(self):
        self.assertEqual(self.kept(STACK, b"abcd", b"zzzz"), b"abcd")

    def test_files_admit_the_shift_alone_word_by_word(self):
        mine, other = words(0x100, 0x200, 0x300), words(0x500, 0x601, 0x300)
        self.assertEqual(self.kept(FILES, mine, other), words(0x100, 0x601, 0x300))

    def test_a_header_copy_is_the_header_of_each_rom(self):
        self.assertEqual(self.kept(ROM, HEADER[8:12], LONGER[8:12], 8), HEADER[8:12])
        self.assertEqual(self.kept(ROM, HEADER[8:12], b"zzzz", 8), b"zzzz")
        self.assertEqual(self.kept(ROM, b"zzzz", LONGER[8:12], 8), LONGER[8:12])

    def test_a_tail_is_free_past_a_common_count(self):
        self.assertEqual(self.kept(TAIL, words(1, 5, 6), words(1, 5, 9)), words(1, 5, 6))
        self.assertEqual(self.kept(TAIL, words(1, 5, 6), words(1, 7, 9)), words(1, 7, 6))
        for counts in ((1, 2), (3, 3)):
            other = words(counts[1], 5, 9)
            self.assertEqual(self.kept(TAIL, words(counts[0], 5, 6), other), other)


class MemoryBench(Bench):
    def setUp(self):
        super().setUp()
        self.original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        self.scene = load(self.bench.store(fabric.scene()))
        main = bytearray(REGIONS["main"].size)
        for name, base in (("arm9", 0), ("overlay1", 0x184B40)):
            image = self.original.images[name]
            main[base:base + len(image)] = image
        fast = self.original.images["arm9-itcm"].ljust(0x8000, b"\0")
        self.memory = {"main": bytes(main), "itcm": fast, "dtcm": bytes(0x4000), "save": bytes(512)}

    def findings(self, change, functions=(), writes=(), exclusions=(), modules=LOADED):
        memory = {name: bytearray(data) for name, data in self.memory.items()}
        change(memory)
        built = Built(self.original, tuple(functions), tuple(writes))
        rules = Rules(self.original, replace(self.scene, exclusions=tuple(exclusions)), built)
        left = Checkpoint(0, 1, modules, b"", self.memory, "rest", 0, *STACKS)
        right = Checkpoint(
            0, 1, modules, b"", {name: bytes(data) for name, data in memory.items()},
            "rest", 0, *STACKS,
        )
        return [(one.what, one.count) for one in rules.memory(left, right)], rules

    def placed(self, address, data):
        return Written(Span("overlay1", address, len(data)), data)


class MemoryTest(MemoryBench):
    def test_placed_code_is_set_aside_and_its_neighbour_is_not(self):
        at = fabric.OVERLAY_FUNCTION - 0x02000000

        def change(memory):
            memory["main"][at:at + 4] = fabric.HOOK

        def more(memory):
            change(memory)
            memory["main"][at + 4] ^= 1

        writes = [self.placed(fabric.OVERLAY_FUNCTION, fabric.HOOK)]
        self.assertEqual(self.findings(change, writes=writes)[0], [])
        self.assertEqual(self.findings(more, writes=writes)[0], [("main memory", 1)])

    def test_placed_code_altered_or_absent_is_seen(self):
        at = fabric.OVERLAY_FUNCTION - 0x02000000
        writes = [self.placed(fabric.OVERLAY_FUNCTION, fabric.HOOK)]

        def alter(memory):
            memory["main"][at:at + 4] = b"zzzz"

        self.assertEqual(self.findings(alter, writes=writes)[0], [("main memory", 4)])
        self.assertEqual(self.findings(lambda memory: None, writes=writes)[0],
                         [("the original code is back at overlay1 0x02185c40, in words", 1)])

    def test_the_original_code_of_an_absent_module_is_not_back(self):
        writes = [self.placed(fabric.OVERLAY_FUNCTION, fabric.HOOK)]
        found, _ = self.findings(lambda memory: None, writes=writes, modules=LOADED[:2])
        self.assertEqual(found, [])

    def test_a_counter_is_set_aside_where_the_original_holds_nothing(self):
        counted = replace(fabric.moved("overlay1", fabric.STUB), counter=fabric.COUNTER)
        at = fabric.COUNTER - fabric.FAST

        def count(memory):
            memory["itcm"][at] = 9

        self.assertEqual(self.findings(count, functions=[counted])[0], [])
        fast = self.memory["itcm"]
        self.memory["itcm"] = fast[:at] + words(5) + fast[at + 4:]
        self.assertEqual(self.findings(count, functions=[counted])[0], [("itcm memory", 1)])

    def test_the_word_after_a_counter_is_compared(self):
        counted = replace(fabric.moved("overlay1", fabric.STUB), counter=fabric.COUNTER)
        at = fabric.COUNTER - fabric.FAST
        for beside in (at - 4, at + 4):
            found, _ = self.findings(
                lambda memory: memory["itcm"].__setitem__(beside, 9), functions=[counted],
            )
            self.assertEqual(found, [("itcm memory", 1)])

    def test_one_word_of_the_original_coming_back_is_seen(self):
        at = fabric.OVERLAY_FUNCTION - 0x02000000

        def change(memory):
            memory["main"][at:at + 4] = fabric.HOOK

        writes = [self.placed(fabric.OVERLAY_FUNCTION, fabric.HOOK * 2)]
        self.assertEqual(self.findings(change, writes=writes)[0],
                         [("the original code is back at overlay1 0x02185c44, in words", 1)])

    def test_a_module_being_loaded_is_compared_word_by_word(self):
        at = fabric.OVERLAY_FUNCTION - 0x02000000
        code = bytes(255 - one for one in self.memory["main"][at + 2:at + 12])
        main = self.memory["main"]
        self.memory["main"] = main[:at + 8] + bytes(8) + main[at + 16:]

        def change(memory):
            memory["main"][at + 2:at + 8] = code[:6]

        writes = [self.placed(fabric.OVERLAY_FUNCTION + 2, code)]
        self.assertEqual(self.findings(change, writes=writes)[0], [])

    def test_a_pointer_follows_a_moved_function_and_no_other(self):
        moved = fabric.moved("overlay1", fabric.PLACED + 4)
        main = self.memory["main"]
        for thumb, target, expected in (
            (0, moved.entry, []), (0, moved.placed, [("main memory", 3)]),
            (1, moved.entry, []), (1, moved.entry | 1, [("main memory", 4)]),
        ):
            here = main[:0x200000] + words(moved.address | thumb) + main[0x200004:]
            self.memory["main"] = here
            found, rules = self.findings(
                lambda memory: memory["main"].__setitem__(slice(0x200000, 0x200004), words(target)),
                functions=[moved],
            )
            self.assertEqual((found, rules.pointers), (expected, int(not expected)))

    def test_a_pointer_never_follows_another_moved_function(self):
        one = fabric.moved("overlay1", fabric.PLACED)
        two = replace(one, address=one.address + 0x40, entry=fabric.PLACED_TWO)
        main, seen = self.memory["main"], [("main memory", 8)]
        self.memory["main"] = main[:0x200000] + words(one.address, two.address) + main[0x200008:]
        for targets, expected in (((one, two), []), ((two, one), seen)):
            held = words(*(target.entry for target in targets))
            found, _ = self.findings(
                lambda memory: memory["main"].__setitem__(slice(0x200000, 0x200008), held),
                functions=[one, two],
            )
            self.assertEqual(found, expected)

    def test_code_that_the_original_alone_changed_is_seen(self):
        at = fabric.OVERLAY_FUNCTION - 0x02000000
        main = self.memory["main"]

        def change(memory):
            memory["main"][at:at + 8] = fabric.HOOK * 2

        for size in (4, 8):
            self.memory["main"] = main[:at] + b"zzzz" * (size // 4) + main[at + size:]
            writes = [self.placed(fabric.OVERLAY_FUNCTION, fabric.HOOK * 2)]
            found, _ = self.findings(change, writes=writes)
            self.assertEqual(found, [("main memory", size)])

    def test_a_pointer_to_a_function_that_keeps_its_entry_does_not_change(self):
        still = fabric.moved("overlay1", fabric.OVERLAY_FUNCTION | 1)
        main = self.memory["main"]
        self.memory["main"] = main[:0x200000] + words(still.address) + main[0x200004:]

        def change(memory):
            memory["main"][0x200000] |= 1

        self.assertEqual(self.findings(change, functions=[still])[0], [("main memory", 1)])

    def test_a_pointer_to_the_new_place_of_a_function_that_keeps_its_entry_follows_it(self):
        still = fabric.moved("overlay1", fabric.OVERLAY_FUNCTION)
        main = self.memory["main"]
        for thumb, target, expected in (
            (0, still.placed, []), (1, still.placed | 1, []),
            (0, still.placed + 4, [("main memory", 4)]), (1, still.placed, [("main memory", 4)]),
        ):
            here = main[:0x200000] + words(still.address | thumb) + main[0x200004:]
            self.memory["main"] = here
            found, rules = self.findings(
                lambda memory: memory["main"].__setitem__(slice(0x200000, 0x200004), words(target)),
                functions=[still],
            )
            self.assertEqual((found, rules.pointers), (expected, int(not expected)))

    def test_a_pointer_to_a_function_of_an_absent_module_is_seen(self):
        moved = fabric.moved("overlay0", fabric.PLACED)
        main = self.memory["main"]
        self.memory["main"] = main[:0x200000] + words(moved.address) + main[0x200004:]

        def change(memory):
            memory["main"][0x200000:0x200004] = words(moved.entry)

        self.assertEqual(self.findings(change, functions=[moved])[0], [("main memory", 3)])

    def test_the_guards_of_the_stacks_are_compared_and_live_words_counted(self):
        known = load_exclusions(EXCLUSIONS)
        stacks = known["main-stack"], known["interrupt-stack"]
        main = self.memory["main"]
        self.memory["main"] = main[:0x7860C] + words(0x027E3B28) + main[0x78610:]
        for address, expected, live in (
            (0x027E3B24, [], 0), (0x027E3B28, [], 1), (0x027E3F78, [], 0),
            (0x027E0080, [("dtcm memory", 1)], 0), (0x027E3B7C, [("dtcm memory", 1)], 0),
            (0x027E3B80, [("dtcm memory", 1)], 0), (0x027E3F7C, [("dtcm memory", 1)], 0),
        ):
            found, rules = self.findings(
                lambda memory: memory["dtcm"].__setitem__(address - 0x027E0000, 9),
                exclusions=stacks,
            )
            counted = sum(one.live_words for one in rules.used.values())
            self.assertEqual((found, counted), (expected, live), hex(address))

    def test_only_the_dead_words_of_a_stack_are_set_aside(self):
        one = load_exclusions(EXCLUSIONS)["main-stack-dead"]
        main = self.memory["main"]
        kept, saved = 0x027E3B28, 0x7860C
        self.memory["main"] = main[:saved] + words(kept) + main[saved + 4:]
        for address, expected in (
            (0x027E0084, []), (kept - 4, []), (kept - 1, []), (kept, [("dtcm memory", 1)]),
            (kept + 8, [("dtcm memory", 1)]), (0x027E3B78, [("dtcm memory", 1)]),
            (0x027E0080, [("dtcm memory", 1)]), (0x027E3B7C, [("dtcm memory", 1)]),
        ):
            found, _ = self.findings(
                lambda memory: memory["dtcm"].__setitem__(address - 0x027E0000, 9),
                exclusions=[one],
            )
            self.assertEqual(found, expected, hex(address))

    def test_the_lower_of_two_stack_pointers_says_what_is_dead(self):
        one = load_exclusions(EXCLUSIONS)["main-stack-dead"]
        main, saved = self.memory["main"], 0x7860C
        self.memory["main"] = main[:saved] + words(0x027E3B28) + main[saved + 4:]

        def change(memory):
            memory["main"][saved:saved + 4] = words(0x027E3B20)
            memory["dtcm"][0x3B1C] = memory["dtcm"][0x3B20] = 9

        found, _ = self.findings(change, exclusions=[one])
        self.assertEqual(found, [("main memory", 1), ("dtcm memory", 1)])

    def test_a_running_thread_tells_its_own_stack_pointer(self):
        one = load_exclusions(EXCLUSIONS)["main-stack"]
        main = self.memory["main"]
        memory = self.memory | {"main": main[:0x7860C] + words(0x027E3B28) + main[0x78610:]}
        for stack, live in ((0x02078710, 0x027E3B28), (0x027E3A00, 0x027E3A00)):
            shown = Checkpoint(0, 1, LOADED, b"", memory, "point", 0, stack, 0x027E3F7C)
            self.assertEqual(shown.live_stack(one), live)

    def test_an_exclusion_of_an_overlay_stops_under_another(self):
        one = Exclusion("x", Span("overlay1", fabric.SCORE - 4, 8), TAIL, "Because.")
        at = fabric.SCORE - 0x02000000
        seen = [("main memory", 1)]
        for modules, expected in (
            (("arm9", "overlay1"), []), (("arm9",), []), (("arm9", "overlay0"), seen),
        ):
            found, rules = self.findings(
                lambda memory: memory["main"].__setitem__(at, 9), exclusions=[one], modules=modules,
            )
            hidden = rules.used["x"].checkpoints
            self.assertEqual((found, hidden), (expected, int(not expected)), modules)

    def test_every_memory_is_compared(self):
        for name in self.memory:
            found, _ = self.findings(lambda memory: memory[name].__setitem__(-1, 9))
            self.assertEqual(found, [(f"{name} memory", 1)])

    def test_a_counter_cuts_the_write_that_holds_it(self):
        one = Written(Span("arm9-itcm", 0x01FF8000, 12), bytes(range(12)))
        pieces = without_counters(one, [0x01FF8004])
        self.assertEqual([(piece.span.address, piece.data) for piece in pieces],
                         [(0x01FF8000, bytes(range(4))), (0x01FF8008, bytes(range(8, 12)))])
        self.assertEqual(without_counters(one, [0x01FF8000, 0x01FF8004, 0x01FF8008]), [])
