import json

from player.built import open_built
from player.cartridge import identify
from player.errors import Refused
from player.exclusion import FILES, FRAME, SOUND, STACK, load_exclusions
from player.scene import EXCLUSIONS
from tests import fabric
from tests.played import PlayBench
from tests.test_documents import Bench, excluded
from tests.test_rules import MemoryBench, words

CURSOR = 0x0216698C
FIRST, LAST = 0x027E0084, 0x027E3B7B
PLACES = {
    "sound-progress": (0x020788E0, 0x02078B40),
    "sound-driver-copy": (0x020857E0, 0x020869A8),
    "sound-driver-second-copy": (0x020869C0, 0x02087B88),
}


class PlaceTest(MemoryBench):
    def setUp(self):
        super().setUp()
        self.known = load_exclusions(EXCLUSIONS)

    def changed(self, address, exclusions):
        return self.findings(
            lambda memory: memory["main"].__setitem__(address - fabric.MAIN, 9),
            exclusions=exclusions,
        )[0]

    def test_the_sound_is_set_aside_to_its_last_byte_and_no_further(self):
        sounds = [one for one in self.known.values() if one.rule == SOUND]
        self.assertEqual({one.name for one in sounds}, set(PLACES))
        for first, end in PLACES.values():
            for address in (first, end - 1):
                self.assertEqual(self.changed(address, sounds), [], hex(address))
            for address in (first - 1, end):
                seen = self.changed(address, sounds)
                self.assertEqual(seen, [("main memory", 1)], hex(address))

    def test_the_orders_of_the_game_to_the_sound_are_compared(self):
        for address in (0x02078B40, 0x02078B5F, 0x02078B60, 0x02078B78, 0x0207A35F):
            seen = self.changed(address, self.known.values())
            self.assertEqual(seen, [("main memory", 1)], hex(address))

    def cursors(self, mine, other, at=CURSOR):
        at -= fabric.MAIN
        main = self.memory["main"]
        self.memory["main"] = main[:at] + words(mine) + main[at + 4:]
        found, _ = self.findings(
            lambda memory: memory["main"].__setitem__(slice(at, at + 4), words(other)),
            exclusions=[self.known["text-cursor-in-frame"]],
        )
        return bool(found)

    def test_a_cursor_is_set_aside_when_both_lie_in_the_main_stack(self):
        self.assertFalse(self.cursors(FIRST, LAST))
        self.assertFalse(self.cursors(LAST, FIRST))

    def test_a_cursor_out_of_the_main_stack_is_seen_on_either_side(self):
        for out in (FIRST - 1, LAST + 1, 0x027E3B84, CURSOR, 0):
            self.assertTrue(self.cursors(FIRST, out), hex(out))
            self.assertTrue(self.cursors(out, FIRST), hex(out))

    def test_the_words_beside_the_cursor_are_compared(self):
        for at in (CURSOR - 4, CURSOR + 4):
            self.assertTrue(self.cursors(FIRST, LAST, at), hex(at))

    def test_the_progress_of_the_sound_alone_is_watched(self):
        one = self.known["sound-progress"]
        self.assertTrue(one.watched)
        self.assertFalse(any(self.known[name].watched for name in PLACES if name != one.name))


class ReadingTest(Bench):
    stack = excluded(name="pile", rule=STACK, module="arm9-dtcm", address="0x027e0100",
                     pointer="interrupts")

    def read(self, *entries):
        document = {"schema": 1, "exclusions": list(entries)}
        return load_exclusions(self.bench.store(document, "exclusions"))

    def test_a_frame_names_a_stack(self):
        found = self.read(excluded(rule=FRAME, stack="pile"), self.stack)
        self.assertEqual(found["one"].stack, found["pile"].span)
        files = excluded(name="files", rule=FILES, address="0x02200000")
        for name in ("files", "one", "absent"):
            with self.assertRaisesRegex(Refused, "stack: expected one of pile"):
                self.read(excluded(rule=FRAME, stack=name), self.stack, files)

    def test_a_faulty_sound_or_frame_is_refused(self):
        for changes, reason in (
            ({"rule": SOUND}, "watched goes with the rule sound"),
            ({"rule": SOUND, "watched": 1}, "expected true or false"),
            ({"rule": SOUND, "watched": True, "bytes": 9}, "whole words"),
            ({"rule": SOUND, "watched": True, "bytes": 8196}, "from 4 to 8192"),
            ({"rule": FRAME}, "stack goes with the rule frame"),
            ({"rule": FRAME, "stack": "pile", "bytes": 8}, "from 4 to 4"),
            ({"watched": True}, "watched goes with"), ({"stack": "pile"}, "stack goes with"),
        ):
            with self.assertRaisesRegex(Refused, reason):
                self.read(excluded(**changes), self.stack)

    def test_one_place_alone_is_watched(self):
        one = excluded(rule=SOUND, watched=True)
        for watched in (False, True):
            two = one | {"name": "two", "address": "0x02200000", "watched": watched}
            if not watched:
                self.assertEqual(len(self.read(one, two)), 2)
                continue
            with self.assertRaisesRegex(Refused, "one place at a time"):
                self.read(one, two)


class WatchTest(PlayBench):
    def played(self, kind):
        path = self.settled(fabric.scene(exclusions=["sound-progress"]))
        self.bench.fault(kind, 1006)
        built = self.bench.build()
        status, out, errors = self.run_cli("compare", path, "--built", built, "--json")
        self.assertEqual(errors, "")
        self.bench.fault(kind, 1006)
        return status, json.loads(out), self.run_cli("compare", path, "--built", built)[1]

    def test_the_sound_of_the_other_processor_is_set_aside(self):
        status, told, shown = self.played("sound")
        self.assertEqual((status, told["verdict"], told["sound_written"]), (0, "equal", None))
        self.assertIn("excluded: sound-progress, at most 1 bytes of 608", shown)

    def test_a_write_of_the_game_there_or_a_lost_one_ends_the_exclusion(self):
        for kind, reason in (
            ("sound-by-arm9", "built: the arm9 wrote 0x020788e0 at picture "),
            ("sound-by-dma9", "built: the dma9 wrote 0x020788e0 at picture "),
            ("sound-lost", "built: 1 writes were lost, by picture "),
        ):
            status, told, shown = self.played(kind)
            self.assertEqual((status, told["verdict"]), (1, "DIVERGES"), kind)
            self.assertEqual(self.found(told), ["main memory"])
            self.assertIn(f"  sound compared after all: {reason}", shown)

    def test_a_write_is_known_before_the_checkpoint_that_follows_it_is_judged(self):
        _, told, _ = self.played("sound-by-arm9")
        self.assertEqual([one["checkpoint"] for one in told["divergences"]], [2, 3, 4, 5])

    def test_a_write_while_the_rest_is_waited_for_is_known_at_that_checkpoint(self):
        kind, path = "sound-while-waiting", self.bench.store(
            fabric.scene(exclusions=["sound-progress"])
        )
        self.bench.fault(kind, 9999)
        found = json.loads(self.run_cli("record", path, "--json")[1])["checkpoints"]
        document = json.loads(path.read_text()) | {"expected": [one["expected"] for one in found]}
        self.bench.fault(kind, 1008)
        path, built = self.bench.store(document), self.bench.build()
        told = json.loads(self.run_cli("compare", path, "--built", built, "--json")[1])
        self.assertEqual([one["checkpoint"] for one in told["divergences"]], [2, 3, 4, 5])

    def test_one_write_ends_the_exclusion_until_the_end_of_the_scene(self):
        status, told, shown = self.played("sound-once")
        self.assertEqual((status, told["verdict"]), (1, "DIVERGES"))
        self.assertEqual([one["checkpoint"] for one in told["divergences"]], [2, 3, 4, 5])
        self.assertIn("  sound compared after all: built: the arm9 wrote 0x020788e0", shown)

    def test_a_write_of_the_original_alone_ends_the_exclusion(self):
        status, told, shown = self.played("sound-by-original")
        self.assertEqual((status, told["verdict"]), (1, "DIVERGES"))
        self.assertEqual([one["checkpoint"] for one in told["divergences"]], [2, 3, 4, 5])
        self.assertIn("  sound compared after all: original: the arm9 wrote 0x020788e0", shown)


class PlaceOfCodeTest(Bench):
    def test_the_thumb_bit_does_not_part_two_functions_at_one_place(self):
        functions = fabric.built()[1]["functions"]
        original = identify(self.bench.rom, fabric.digest(fabric.rom()))
        for thumb in (0, 1):
            twin = functions[1] | {"placed": f"{fabric.PLACED | thumb:#010x}"}
            path = self.bench.build(listing={"functions": [functions[0], twin]})
            with self.assertRaisesRegex(Refused, "a place is listed twice"):
                open_built(path, original, self.bench.map)
