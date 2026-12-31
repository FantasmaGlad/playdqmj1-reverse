import struct
from dataclasses import replace

from player.cartridge import identify
from player.errors import Refused
from player.explained import TRAP, Words
from player.function import Function
from player.moved import Moves
from tests import fabric
from tests.test_documents import Bench
from tests.test_moved import call

BASE, MAIN = fabric.OVERLAY_BASE, fabric.MAIN
ONE, TWO, STILL, TABLE, HOLE = (BASE + at for at in (0x200, 0x210, 0x400, 0x500, 0x600))
FAR, FAR_TABLE = MAIN + 0x400, MAIN + 0x500
RETURN = 0xE12FFF1E
CHANGED, STALE = "changed and nothing listed explains it", "still leads to the old place"
THUMB_CALL = 0xF800F000


def swapped(first=ONE, second=TWO, module="overlay1"):
    return (
        Function(module, first, "one", second, second, None, False),
        Function(module, second, "two", first, first, None, False),
    )


def written(address, placed=None, module="overlay1"):
    placed = placed or address
    return Function(module, address, "written", placed, address, None, True)


class ExplainedBench(Bench):
    def setUp(self):
        super().setUp()
        self.original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        self.before = {name: bytearray(one) for name, one in self.original.images.items()}
        self.told = {name: [] for name in self.before if name != "arm9-dtcm"}
        self.told["overlay1"] = [(ONE, 16, "arm"), (TWO, 16, "arm"), (STILL, 16, "arm")]
        self.told["arm9"] = [(FAR, 16, "arm")]
        self.put(self.before, "overlay1", ONE, 1, 2, 3, RETURN)
        self.put(self.before, "overlay1", TWO, 4, 5, 6, RETURN)
        self.put(self.before, "overlay1", STILL, call(STILL, ONE), TWO, TWO + 8, RETURN)
        self.put(self.before, "overlay1", TABLE, ONE, TWO, TWO + 8, TWO + 16)
        self.put(self.before, "arm9", FAR, 7, 8, ONE, RETURN)
        self.put(self.before, "arm9", FAR_TABLE, ONE, TWO)
        self.after = {name: bytearray(one) for name, one in self.before.items()}

    def put(self, images, module, address, *words):
        at = address - self.original.base_of(module)
        images[module][at:at + 4 * len(words)] = struct.pack(f"<{len(words)}I", *words)

    def both(self, module, address, *words):
        for images in (self.before, self.after):
            self.put(images, module, address, *words)

    def move(self):
        self.put(self.after, "overlay1", TWO, 1, 2, 3, RETURN)
        self.put(self.after, "overlay1", ONE, 4, 5, 6, RETURN)
        self.put(self.after, "overlay1", STILL, call(STILL, TWO), ONE, ONE + 8)
        self.put(self.after, "overlay1", TABLE, TWO, ONE, ONE + 8)
        self.put(self.after, "arm9", FAR + 8, TWO)
        self.put(self.after, "arm9", FAR_TABLE, TWO, ONE)

    def check(self, functions=None):
        for module, told in self.told.items():
            image = bytes(self.before[module])
            fabric.store_facts(self.bench.map, fabric.facts(module, image, *told))
        original, built = (
            replace(self.original, images={name: bytes(one) for name, one in images.items()})
            for images in (self.before, self.after)
        )
        moves = Moves(original, built, functions or swapped(), self.bench.map)
        moves.check()
        return [(one.module, one.address) for one in Words(moves).check()]

    def refused(self, module, address, reason, functions=None):
        with self.assertRaisesRegex(Refused, f"{module} {address:#010x} (is )?{reason}"):
            self.check(functions)

    def refused_with(self, module, address, word, reason):
        kept = bytes(self.after[module])
        self.put(self.after, module, address, word)
        self.refused(module, address, reason)
        self.after[module][:] = kept


class ExplainedTest(ExplainedBench):
    def test_what_follows_two_moved_functions_is_admitted(self):
        self.move()
        self.assertEqual(self.check(), [])

    def test_a_table_that_does_not_follow_is_refused(self):
        self.move()
        for module, address, word, reason in (
            ("overlay1", TABLE, ONE, STALE), ("overlay1", TABLE + 4, TWO, STALE),
            ("overlay1", TABLE, TWO + 4, CHANGED), ("overlay1", TABLE + 8, TWO + 8, STALE),
            ("overlay1", TABLE + 12, ONE + 16, CHANGED), ("overlay1", TABLE + 16, 9, CHANGED),
            ("overlay1", BASE, 9, CHANGED), ("arm9", FAR_TABLE, ONE, STALE),
            ("arm9", FAR + 8, ONE, STALE), ("arm9-itcm", fabric.FAST + 4, 9, CHANGED),
            ("overlay2", BASE + 4, 9, CHANGED), ("arm9", MAIN + 0xB68, 9, CHANGED),
        ):
            self.refused_with(module, address, word, reason)

    def test_a_function_left_in_place_that_does_not_follow_is_refused(self):
        self.move()
        for at, word, reason in (
            (0, call(STILL, ONE), STALE), (0, call(STILL, TWO + 8), CHANGED),
            (0, call(STILL, TWO) ^ 0x01000000, CHANGED), (4, TWO, STALE), (8, TWO + 8, STALE),
            (12, RETURN ^ 1, CHANGED),
        ):
            self.refused_with("overlay1", STILL + at, word, reason)

    def test_a_moved_function_that_the_listing_forgets_is_refused(self):
        self.move()
        self.both("arm9", FAR + 8, 0)
        self.both("arm9", FAR_TABLE, 0, 0)
        one, two = swapped()
        self.refused("overlay1", ONE, CHANGED, (two,))
        self.refused("overlay1", TWO, CHANGED, (one,))

    def test_an_overlay_never_follows_what_moved_in_another(self):
        self.move()
        self.both("overlay2", BASE + 0x500, ONE)
        self.assertEqual(self.check(), [])
        self.refused_with("overlay2", BASE + 0x500, TWO, CHANGED)

    def test_a_word_that_leads_out_of_what_an_overlay_sees_is_no_branch(self):
        self.move()
        for images in (self.before, self.after):
            images["overlay2"] += bytes(0x100)
        beyond = BASE + fabric.OVERLAY_SIZE + 0x10
        self.put(self.before, "overlay1", ONE, call(ONE, beyond))
        self.put(self.after, "overlay1", TWO, call(ONE, beyond))
        self.assertEqual(self.check(), [])
        self.put(self.after, "overlay1", TWO, call(TWO, beyond))
        with self.assertRaisesRegex(Refused, f"one, .* not the original at {TWO:#010x}"):
            self.check()

    def test_an_overlay_follows_what_moved_in_the_program(self):
        for module, first in (("arm9", FAR), ("arm9-itcm", fabric.FAST)):
            self.setUp()
            second = first + 16
            self.told["overlay1"] = [(STILL, 16, "arm")]
            self.told[module] = [(first, 16, "arm"), (second, 16, "arm")]
            self.both(module, first, 7, 8, 9, RETURN, 10, 11, 12, RETURN)
            self.put(self.after, module, first, 10, 11, 12, RETURN, 7, 8, 9, RETURN)
            self.both("overlay1", STILL, call(STILL, first), second, 3, RETURN)
            self.refused("overlay1", STILL, STALE, swapped(first, second, module))
            self.put(self.after, "overlay1", STILL, call(STILL, second), first)
            self.assertEqual(self.check(swapped(first, second, module)), [])

    def test_a_place_shared_by_two_overlays_is_never_guessed(self):
        self.move()
        self.told["overlay0"] = [(ONE, 16, "arm")]
        self.refused("arm9", FAR + 8, CHANGED)
        self.put(self.after, "arm9", FAR + 8, ONE)
        self.refused("arm9", FAR + 8, STALE)

    def test_a_function_of_another_overlay_wins_over_the_inside_of_a_moved_one(self):
        self.move()
        self.told["overlay0"] = [(ONE + 8, 8, "arm")]
        self.both("arm9", FAR, call(FAR, ONE + 8), ONE + 8)
        self.assertEqual(self.check(), [])
        self.refused_with("arm9", FAR, call(FAR, TWO + 8), CHANGED)
        self.refused_with("arm9", FAR + 4, TWO + 8, CHANGED)

    def test_a_number_inside_a_moved_function_stays_and_is_told(self):
        self.move()
        self.both("arm9", FAR_TABLE + 8, ONE + 5)
        self.assertEqual(self.check(), [("arm9", FAR_TABLE + 8)])
        self.refused_with("arm9", FAR_TABLE + 8, TWO + 5, CHANGED)
        self.both("arm9", FAR, call(FAR, ONE + 8))
        self.refused("arm9", FAR, STALE)

    def test_nothing_reaches_the_inside_of_a_written_function(self):
        self.after = {name: bytearray(one) for name, one in self.before.items()}
        self.refused("overlay1", STILL + 8, STALE, (written(TWO),))
        self.both("overlay1", STILL + 8, 0)
        self.refused("overlay1", TABLE + 8, STALE, (written(TWO),))
        self.both("overlay1", TABLE + 8, 0)
        self.assertEqual(self.check((written(TWO),)), [])

    def test_a_table_names_the_entry_and_not_the_code(self):
        self.told["overlay1"] = [(ONE, 32, "arm"), (STILL, 16, "arm")]
        self.both("overlay1", STILL, 0, 0, 0, RETURN)
        self.both("overlay1", TABLE, ONE, 0, 0)
        self.both("arm9", FAR_TABLE, 0, 0)
        self.put(self.after, "overlay1", ONE, 0xEA000002, TRAP, TRAP, TRAP, 9, RETURN)
        function = written(ONE, ONE + 16)
        self.assertEqual(self.check((function,)), [])
        self.put(self.after, "overlay1", TABLE, ONE + 16)
        self.refused("overlay1", TABLE, CHANGED, (function,))

    def test_thumb_code_left_in_place_that_calls_what_moved_is_refused(self):
        self.move()
        start = BASE + 0x702
        self.told["overlay1"].append((start, 6, "thumb"))
        for target, admitted in ((ONE, False), (ONE + 16 + 16, True)):
            for to_arm in (True, False):
                away = target - (start + 4)
                away += 2 if to_arm and away % 4 else 0
                kind = 0xE800 if to_arm else 0xF800
                halves = 0xF000 | away >> 12 & 0x7FF, kind | away >> 1 & 0x7FF, 0x4770
                code = struct.pack("<3H", *halves)
                for images in (self.before, self.after):
                    images["overlay1"][0x702:0x708] = code
                if admitted:
                    self.assertEqual(self.check(), [], (target, to_arm))
                else:
                    self.refused("overlay1", start, STALE)

    def test_a_call_changes_of_instruction_set_with_the_function(self):
        whole, half, caller = BASE + 0x604, BASE + 0x612, BASE + 0x702
        self.told["overlay1"] = [(ONE, 16, "arm"), (STILL, 16, "arm")]
        self.told["overlay1"] += [(whole, 14, "thumb"), (half, 6, "thumb"), (caller, 6, "thumb")]
        self.both("overlay1", STILL + 8, 0)
        for at, target in ((STILL, whole), (STILL + 4, half)):
            away = target - at - 8
            self.both("overlay1", at, 0xFA000000 | away % 4 // 2 << 24 | away >> 2 & 0xFFFFFF)
        self.both("overlay1", TABLE + 8, 0)
        down = ONE - (caller + 4) + 2
        code = 0xF000 | down >> 12 & 0x7FF, 0xE800 | down >> 1 & 0x7FF, 0x4770
        for images in (self.before, self.after):
            images["overlay1"][0x702:0x708] = struct.pack("<3H", *code)
        still = [replace(written(one), entry=one | 1) for one in (whole, half)]
        self.assertEqual(self.check((*still, written(ONE))), [])

    def test_thumb_code_given_up_is_not_read_as_data(self):
        thumb = BASE + 0x604
        self.told["overlay1"] = [(ONE, 16, "arm"), (thumb, 8, "thumb")]
        for images in (self.before, self.after):
            images["overlay1"][0x200:0x210] = images["overlay1"][0x500:0x510] = bytes(16)
            images["arm9"][0x400:0x410] = images["arm9"][0x500:0x510] = bytes(16)
        self.both("overlay1", STILL, 0, 0, 0)
        self.put(self.after, "overlay1", thumb, TRAP, TRAP)
        self.assertEqual(self.check((written(thumb, fabric.PLACED),)), [])
        self.refused("overlay1", thumb, CHANGED, (written(ONE),))

    def test_a_thumb_call_of_the_program_inside_a_moved_function_is_refused(self):
        self.move()
        start, target = MAIN + 0x602, ONE + 8
        self.told["arm9"].append((start, 6, "thumb"))
        away = target - start - 4 + 2
        for images in (self.before, self.after):
            images["arm9"][0x602:0x608] = struct.pack(
                "<3H", 0xF000 | away >> 12 & 0x7FF, 0xE800 | away >> 1 & 0x7FF, 0x4770,
            )
        self.refused("arm9", start, STALE)
        self.told["overlay0"] = [(target, 8, "arm")]
        self.assertEqual(self.check(), [])

    def test_the_c_calls_the_start_of_a_function(self):
        gone = HOLE + 0x40
        self.told["overlay1"] += [(HOLE, 16, "arm"), (gone, 16, "arm")]
        self.both("overlay1", STILL, 0, 0, 0)
        self.move()
        self.put(self.after, "overlay1", STILL, 0, 0, 0)
        left = replace(written(gone, fabric.PLACED), entry=fabric.PLACED)
        functions = *swapped(), written(HOLE), left
        for target, admitted in (
            (TWO, True), (STILL, True), (FAR, True), (HOLE + 8, True), (0x02300000, True),
            (ONE + 4, False), (STILL + 4, False), (FAR - 4, False), (TABLE, False),
            (gone, False),
        ):
            self.put(self.after, "overlay1", HOLE, call(HOLE, target), RETURN)
            if admitted:
                self.assertEqual(self.check(functions), [], hex(target))
            else:
                self.refused("overlay1", HOLE, "calls what is not the start", functions)

    def test_the_c_past_the_fast_code_calls_the_start_of_a_function(self):
        self.move()
        self.told["overlay1"].append((HOLE, 16, "arm"))
        end = fabric.FAST + fabric.FAST_SIZE
        longer = struct.unpack_from("<2I", self.before["arm9"], 0xB68)
        self.put(self.after, "arm9", MAIN + 0xB68, *(one + 8 for one in longer))
        self.after["arm9-itcm"] += bytes(8)
        functions = *swapped(), written(HOLE)
        for target, admitted in ((end + 4, True), (FAR, True), (FAR + 4, False)):
            self.put(self.after, "arm9-itcm", end, call(end, target))
            if admitted:
                self.assertEqual(self.check(functions), [])
            else:
                self.refused("arm9-itcm", end, "calls what is not the start", functions)

    def test_space_given_up_holds_the_trap_or_code_that_something_reaches(self):
        self.told["overlay1"] += [(HOLE, 16, "arm"), (HOLE + 0x20, 16, "arm")]
        self.both("overlay1", STILL + 8, 0)
        kept = written(TWO), written(HOLE)
        self.both("overlay1", TABLE + 8, 0)
        self.put(self.after, "overlay1", TWO, TRAP, TRAP, TRAP, TRAP)
        functions = *kept, written(HOLE + 0x20, HOLE + 8)
        self.put(self.after, "overlay1", HOLE + 0x20, call(HOLE + 0x20, HOLE + 8) & ~0x01000000)
        self.put(self.after, "overlay1", HOLE + 0x24, TRAP, TRAP, TRAP)
        self.put(self.after, "overlay1", HOLE + 8, 5, RETURN)
        self.assertEqual(self.check(functions), [])
        for alone in (9, HOLE + 0x2C):
            self.put(self.after, "overlay1", HOLE + 0x28, alone, 9)
            self.refused("overlay1", HOLE + 0x28, CHANGED, functions)
        self.put(self.after, "overlay1", HOLE + 0x2C, TRAP)
        for reach in (call(HOLE + 8, HOLE + 0x28), HOLE + 0x28, THUMB_CALL | 0xE << 16):
            self.put(self.after, "overlay1", HOLE + 8, reach)
            self.assertEqual(self.check(functions), [], hex(reach))

    def test_a_word_shared_with_thumb_code_given_up_is_judged_by_halves(self):
        self.told["overlay1"] = [(ONE, 6, "thumb"), (HOLE + 2, 10, "thumb")]
        self.both("overlay1", STILL, 0, 0, 0, RETURN)
        self.both("overlay1", TABLE, 0, 0, 0)
        self.both("arm9", FAR + 8, 0)
        self.both("arm9", FAR_TABLE, 0, 0)
        functions = written(ONE), written(HOLE + 2)
        ending, beginning = (
            struct.unpack_from("<I", self.before["overlay1"], at)[0] for at in (0x204, 0x600)
        )
        self.put(self.after, "overlay1", ONE + 4, ending & 0xFFFF0000 | TRAP & 0xFFFF)
        self.put(self.after, "overlay1", HOLE, beginning & 0xFFFF | 0x46C0 << 16)
        self.assertEqual(self.check(functions), [])
        for address, word in (
            (ONE + 4, ending ^ 1), (ONE + 4, ending ^ 1 << 16), (HOLE, beginning ^ 1),
            (HOLE, beginning ^ 1 << 16),
        ):
            kept = bytes(self.after["overlay1"])
            self.put(self.after, "overlay1", address, word)
            self.refused("overlay1", address, CHANGED, functions)
            self.after["overlay1"][:] = kept

    def test_fast_code_that_nobody_wrote_is_refused(self):
        self.move()
        self.after["arm9-itcm"] += struct.pack("<2I", 0, 9)
        longer = struct.unpack_from("<2I", self.before["arm9"], 0xB68)
        self.put(self.after, "arm9", MAIN + 0xB68, *(one + 8 for one in longer))
        self.refused("arm9-itcm", fabric.FAST + fabric.FAST_SIZE + 4, CHANGED)
        self.after["arm9-itcm"][-4:] = bytes(4)
        self.assertEqual(self.check(), [])

    def test_every_listed_function_is_in_the_map_and_none_overlaps(self):
        with self.assertRaisesRegex(Refused, "written is not in the map"):
            self.check((written(TABLE),))
        self.told["overlay1"].append((ONE + 12, 4, "arm"))
        with self.assertRaisesRegex(Refused, "two functions overlap"):
            self.check()
