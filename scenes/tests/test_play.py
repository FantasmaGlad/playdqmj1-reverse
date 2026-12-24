import json
from dataclasses import replace
from pathlib import Path
from unittest import mock

from player import cli
from player.built import open_built
from player.cartridge import identify
from player.compare import judge
from player.memory import Span
from player.rules import Rules
from player.scene import load
from player.session import Checkpoint, fingerprint, live_objects
from tests import fabric
from tests.played import PlayBench


class CompareTest(PlayBench):
    def test_the_same_game_is_equal_and_its_passages_are_counted(self):
        status, told, _ = self.compare()
        self.assertEqual((status, told["verdict"], told["equal"]), (0, "equal", 6))
        self.assertEqual([one["passages"] for one in told["functions"]], [23, 23])

    def test_a_changed_function_is_seen(self):
        status, told, _ = self.compare(fabric.OTHER_CODE)
        self.assertEqual((status, told["verdict"]), (1, "DIVERGES"))
        self.assertEqual(self.found(told), ["picture", "score", "main memory"])

    def test_one_word_and_one_picture_are_seen(self):
        for kind, expected in (("memory", "main memory"), ("picture", "picture")):
            self.bench.fault(kind, 1010)
            status, told, _ = self.compare()
            self.assertEqual((status, told["verdict"]), (1, "DIVERGES"))
            self.assertEqual(self.found(told), [expected])
            self.assertGreater(told["divergences"][0]["frame"], 1009)

    def test_the_original_code_coming_back_is_seen(self):
        self.bench.fault("graft", 1015)
        status, told, _ = self.compare()
        back = "the original code is back at arm9 0x02000100, in words"
        self.assertEqual((status, self.found(told)), (1, [back]))

    def test_a_module_loaded_on_one_side_alone_is_seen(self):
        self.bench.fault("module", 1002)
        status, told, _ = self.compare()
        self.assertEqual((status, told["verdict"]), (1, "DIVERGES"))
        self.assertRegex(self.found(told)[0], "modules loaded, .*overlay1.* and ")

    def test_an_overlay_read_again_from_the_rom_keeps_the_placed_code(self):
        self.bench.fault("reload", 1005)
        status, told, errors = self.compare()
        self.assertEqual((status, told["verdict"], errors), (0, "equal", ""))
        self.assertEqual([one["passages"] for one in told["functions"]], [23, 23])

    def test_a_module_laid_anew_refuses_a_state_taken_inside_it(self):
        for which, module in ((0, "arm9"), (1, "overlay1")):
            functions = fabric.built()[1]["functions"]
            functions[which]["entry"] = f"{(fabric.STUB, fabric.STUB_TWO)[which]:#010x}"
            status, told, errors = self.compare(functions=functions)
            self.assertEqual((status, told), (1, {}))
            self.assertIn(f"{module} is laid out anew and the state, taken inside it", errors)

    def test_a_counter_never_hides_a_word_of_the_game(self):
        _, listed = fabric.built()
        writes = [*listed["writes"], fabric.write("arm9", fabric.TICKS, bytes(4))]
        place = fabric.MAIN + 0x200
        lie = fabric.function("arm9", place, "never_written", place, fabric.TICKS)
        for kind, functions in (("ticks", [*listed["functions"], lie]), ("mute", [lie])):
            self.bench.fault(kind, 1000)
            status, told, errors = self.compare(functions=functions, writes=writes)
            self.assertEqual((status, told), (1, {}), kind)
            self.assertIn("the counter at 0x02001f00 is in a place of the original", errors)

    def test_an_original_that_shows_something_else_is_refused_before_any_verdict(self):
        path, built = self.settled(), self.bench.build()
        document = json.loads(path.read_text())
        actions = ("repeat",), ("capture", "--name", "one"), ("compare", "--built", built)
        for index, frame in ((3, 1010), (5, 1015)):
            expected = [*document["expected"]]
            expected[index] = "0" * 64
            path.write_text(json.dumps(document | {"expected": expected}))
            for action in actions:
                status, out, errors = self.run_cli(action[0], path, *action[1:])
                self.assertEqual((status, out), (1, ""), action)
                where = f"checkpoint {index}, frame {frame}"
                self.assertIn(f"does not show what is expected at {where}", errors)
        self.assertFalse((self.bench.directory / "states").exists())

    def test_the_text_names_what_was_silent_and_what_was_set_aside(self):
        path = self.settled()
        self.bench.fault("half-mute")
        built = self.bench.build(asleep=True)
        told = self.run_cli("compare", path, "--built", built)[1]
        for line in ("made-up MUTE frames=15 checkpoints=6 equal=6", "    first 23\n",
                     "  written, no passage counted: second\n",
                     "  written without a counter: asleep\n"):
            self.assertIn(line, told)

    def test_the_words_read_as_numbers_are_named(self):
        path, built = self.settled(), self.bench.build()

        def opened(*places):
            return replace(open_built(*places), numbers=(Span("arm9", fabric.TICKS, 4),))

        with mock.patch.object(cli, "open_built", opened):
            told = self.run_cli("compare", path, "--built", built)[1]
        self.assertIn("  read as numbers, inside a moved function: arm9 0x02001f00\n", told)

    def test_an_exclusion_is_counted_and_shown(self):
        chosen = ["position-of-page", "main-stack"]
        path = self.settled(fabric.scene(exclusions=chosen))
        self.bench.fault("flag", 1010)
        status, told, _ = self.run_cli("compare", path, "--built", self.bench.build())
        self.assertEqual(status, 0)
        self.assertIn("excluded: position-of-page, at most 1 bytes of 4, at 3 checkpoints", told)
        self.assertIn("exclusions without use here: main-stack", told)

    def test_without_a_rest_the_instruction_after_the_screens_is_the_instant(self):
        self.bench.fault("spinning")
        path = self.bench.store(fabric.scene())
        out = json.loads(self.run_cli("record", path, "--json")[1])["checkpoints"]
        self.assertEqual({(one["instant"], one["waited"]) for one in out}, {("point", 1)})
        document = json.loads(path.read_text()) | {"expected": [one["expected"] for one in out]}
        status, told, _ = self.run_cli(
            "compare", self.bench.store(document), "--built", self.bench.build(),
        )
        self.assertEqual(status, 0)
        self.assertIn(" point=6\n", told)
        self.assertNotIn("rests where", told)
        self.bench.fault("settling")
        status, told, _ = self.run_cli("compare", path, "--built", self.bench.build())
        self.assertEqual(status, 0)
        self.assertIn("  rests where the original does not, at 6 checkpoints\n", told)

    def test_a_rest_is_preferred_to_the_instruction(self):
        self.bench.fault("both")
        path = self.bench.store(fabric.scene())
        out = json.loads(self.run_cli("record", path, "--json")[1])["checkpoints"]
        self.assertEqual({(one["instant"], one["waited"]) for one in out}, {("rest", 1)})

    def test_a_game_that_never_rests_is_recorded_elsewhere(self):
        path = self.settled()
        self.bench.fault("restless")
        for action in ("record", "repeat"):
            status, _, errors = self.run_cli(action, path)
            self.assertEqual(status, 1)
            self.assertIn("never rests within 3 pictures after checkpoint 0", errors)

    def test_a_rom_late_by_a_picture_is_never_hidden(self):
        for wait, reason in ((2, "random"), (5, "rest reached at another picture"), (9, "no rest")):
            self.bench.fault("late", 1010, wait)
            path = self.settled(fabric.scene(steps=[{"frames": 10, "record": True}]))
            told = self.run_cli("compare", path, "--built", self.bench.build())
            self.assertEqual(told[0], 1)
            self.assertIn(f"  {reason}", told[1])
            self.assertEqual("  not at the same picture at 1 checkpoints" in told[1], wait != 9)

    def test_a_lag_is_counted_up_to_two_pictures_and_refused_beyond(self):
        scene = load(self.bench.store(fabric.scene(objects=[])))
        original = identify(self.bench.rom, scene.rom)
        memory = {"main": bytes(0x400000), "itcm": b"", "dtcm": b"", "save": b""}
        left = Checkpoint(0, 1, ("arm9",), b"", memory, "rest", 0, 0, 0)
        for mine, other, count in ((0, 0, 0), (0, 2, 0), (0, 3, 1), (2, 0, 0), (3, 0, 1)):
            pair = replace(left, waited=mine), replace(left, waited=other)
            found = judge(scene, Rules(original, scene), *pair)
            self.assertEqual(len(found), count, (mine, other))

    def test_a_fingerprint_holds_the_picture_and_each_object(self):
        scene = load(self.bench.store(fabric.scene()))
        memory = {"main": bytes(0x400000), "itcm": b"", "dtcm": b"", "save": b""}
        shown = Checkpoint(0, 1, ("arm9", "overlay1"), b"seen", memory, "rest", 0, 0, 0)
        places = [one.span.start for one in scene.objects]
        changed = [shown, replace(shown, picture=b"else"), replace(shown, modules=("arm9",))]
        for at in places:
            main = bytes(at) + b"\1" + bytes(0x400000 - at - 1)
            changed.append(replace(shown, memory=memory | {"main": main}))
        self.assertEqual(len({fingerprint(scene, one) for one in changed}), len(changed))

    def test_an_object_of_the_fast_data_is_always_compared(self):
        one = {"name": "x", "module": "arm9-dtcm", "address": "0x027e0000", "bytes": 4}
        scene = load(self.bench.store(fabric.scene(objects=[one])))
        self.assertEqual([each.name for each in live_objects(scene, ())], ["x"])

    def test_a_silent_counter_proves_nothing(self):
        self.bench.fault("mute")
        status, told, _ = self.compare()
        self.assertEqual((status, told["verdict"], told["divergences"]), (1, "MUTE", []))
        self.assertEqual(len(told["mute"]), 3)

    def test_one_silent_function_among_those_expected_proves_nothing(self):
        functions = fabric.built()[1]["functions"]
        for blind in ({}, {"counter": None, "placed": functions[1]["address"]}):
            functions[1] |= blind
            self.bench.fault("half-mute")
            status, told, _ = self.compare(functions=functions)
            self.assertEqual((status, told["verdict"]), (1, "MUTE"))
            reason = "overlay1 0x02185c40 is placed and its counter says no passage"
            self.assertEqual(told["mute"], [reason])

    def test_an_original_that_only_moved_is_neither_counted_nor_expected(self):
        functions = fabric.built()[1]["functions"]
        functions[1]["written"] = False
        status, told, _ = self.compare(functions=functions)
        self.assertEqual((status, told["moved"]), (0, 1))
        self.assertEqual([one["name"] for one in told["functions"]], ["first"])
        self.assertEqual([one["module"] for one in told["absent"]], ["overlay1"])
        functions[0]["written"] = False
        status, told, _ = self.compare(functions=functions)
        self.assertEqual((status, told["verdict"], told["moved"]), (1, "MUTE", 2))

    def test_an_expected_function_not_placed_is_named(self):
        absent = {"module": "overlay0", "address": "0x02184b40"}
        document = fabric.scene()
        document["reaches"].append(absent)
        status, told, _ = self.compare(document=document)
        self.assertEqual((status, told["absent"]), (0, [absent]))

    def test_a_scene_that_shows_too_little_proves_nothing(self):
        late = [{"frames": 2, "record": True}, {"frames": 1}]
        never = {"name": "x", "module": "overlay2", "address": f"{fabric.SCORE:#010x}", "bytes": 4}
        for changes, reason in (
            ({"steps": late}, "does not record its last frame"),
            ({"steps": [], "expected": []}, "does not record its last frame"),
            ({"objects": [never]}, "x was never in memory"),
        ):
            status, told, _ = self.compare(document=fabric.scene(**changes))
            self.assertEqual((status, told["verdict"]), (1, "MUTE"))
            self.assertTrue(any(reason in one for one in told["mute"]), told["mute"])

    def test_a_boot_plays_the_built_rom_itself(self):
        for start in ({"kind": "boot"}, {"kind": "save", "sha256": fabric.digest(b"s" * 512)}):
            status, told, errors = self.compare(document=fabric.scene(start=start))
            self.assertEqual((status, told.get("verdict"), errors), (0, "equal", ""))

    def test_values_are_shown_only_when_asked(self):
        self.bench.fault("memory", 1010)
        path, built = self.settled(), self.bench.build()
        plain = self.run_cli("compare", path, "--built", built)[1]
        self.assertIn("    0x02200000\n", plain)
        self.bench.fault("memory", 1010)
        full = self.run_cli("compare", path, "--built", built, "--values")[1]
        self.assertIn("    0x02200000 0x00000000 0x00000001\n", full)


class RepeatTest(PlayBench):
    def test_two_passages_of_the_original_are_identical(self):
        status, out, _ = self.run_cli("repeat", self.settled())
        self.assertEqual(status, 0)
        self.assertIn("made-up equal", out)

    def test_an_emulator_that_does_not_repeat_itself_is_seen(self):
        self.bench.fault("memory", 1015)
        status, out, _ = self.run_cli("repeat", self.settled())
        self.assertEqual(status, 1)
        self.assertIn("DIVERGES", out)


class FaultTest(PlayBench):
    def test_a_faulty_emulator_is_never_a_success(self):
        for kind, frame, reason in (
            ("crash", 1005, "the emulator left, status 3"), ("silence", 1005, "no reply in time"),
            ("refusal", 1005, "ERR refused"), ("garbage", 1005, "out of hexadecimal"),
            ("short", 1005, "expected 1048576 bytes"), ("frame", 1005, "is at frame"),
            ("frozen", 1005, "frame 1005 and 2 more asked"), ("closed", 1005, "closed its output"),
            ("blind", 1005, "held: unreadable reply|await .*: unreadable reply"),
            ("chatter", 1005, "nobody asked for"), ("farewell", 1005, "status 4"),
            ("protocol", 0, "expected 'READY protocol=2'"), ("stillborn", 0, "no such library"),
            ("deaf", 1000, "the memory does not hold it"), ("partial", 1000, "3 bytes stored of 4"),
            ("endless", 1005, "endless reply"),
            ("ahead", 1005, "an instant at frame 1007, out of 1005 to 1005"),
            ("behind", 1005, "an instant at frame 1003, out of 1005 to 1005"),
        ):
            with self.subTest(kind):
                self.bench.fault(kind, frame)
                status, told, errors = self.compare()
                self.assertEqual((status, told), (1, {}))
                self.assertRegex(errors, reason)
                self.assertEqual(self.left_behind(), [])

    def left_behind(self):
        pids = [line.split()[1] for line in self.bench.orders() if line.startswith("pid")]
        return [pid for pid in pids if Path("/proc", pid).exists()]

    def test_an_absent_driver_is_refused(self):
        path = self.settled()
        self.bench.driver.unlink()
        status, _, errors = self.run_cli("repeat", path)
        self.assertEqual(status, 1)
        self.assertIn("does not start", errors)
