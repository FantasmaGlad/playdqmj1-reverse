import contextlib
import io
import json
from unittest import mock

from player import cli, session
from player.emulator import Emulator
from player.errors import Refused
from player.instant import load_instants
from tests import fabric
from tests.played import PlayBench

AWAIT = load_instants().order()[:40]


class OtherActionTest(PlayBench):
    def test_a_missing_prerequisite_is_a_wrong_usage(self):
        path = self.bench.store(fabric.scene())
        for name in ("PLAYDQMJ1_ROM_EUR", "PLAYDQMJ1_SCENE_DRIVER", "PLAYDQMJ1_SCENE_STARTS"):
            told = self.bench.environment() | {name: ""}
            with mock.patch.object(self.bench, "environment", return_value=told):
                self.assertEqual(self.run_cli("repeat", path)[0], 2, name)

    def test_a_start_nobody_has_is_refused(self):
        (self.bench.starts / "one.mln").unlink()
        status, _, errors = self.run_cli("repeat", self.settled())
        self.assertEqual(status, 1)
        self.assertIn("no file of the start directories", errors)

    def test_a_start_file_beyond_the_bounds_is_left_out(self):
        path = self.settled()
        bounds = ("LARGEST_START", 100, "no file"), ("MOST_START_FILES", 0, "more than")
        for name, value, reason in bounds:
            with mock.patch.object(session, name, value):
                status, _, errors = self.run_cli("repeat", path)
            self.assertEqual(status, 1)
            self.assertIn(reason, errors)

    def test_keys_and_stylus_are_sent_as_the_protocol_says(self):
        names = "a", "start", "right", "left", "up", "down", "y"
        pressed = [{"press": [key], "frames": 1} for key in names]
        steps = [*pressed, {"touch": [4, 5], "frames": 1}, {"frames": 1, "record": True}]
        self.settled(fabric.scene(steps=steps))
        self.run_cli("record", self.bench.store(fabric.scene(steps=steps)))
        sent = [line for line in self.bench.orders() if not line.startswith("pid")]
        self.assertTrue(AWAIT.startswith("await 02004058 4 02078638 "))
        masks = ["1", "8", "10", "20", "40", "80", "800"]
        self.assertEqual(sent, [
            *(line for mask in masks for line in (f"keys {mask}", "release")),
            "keys 0", "touch 4 5", "keys 0", "release", AWAIT, "keys 0", "release",
        ])

    def test_a_long_write_lands_piece_after_piece(self):
        data = fabric.filler(9, 40_000)
        with Emulator(self.bench.driver, "x") as emulator:
            emulator.give_file("open", self.bench.rom)
            emulator.patch(fabric.OVERLAYS_AT + 0x2000, data[:0x1800])
            emulator.ask("boot")
            emulator.write("main", 0x300000, data)
            self.assertEqual(emulator.read("main", 0x300000, 40_000), data)
            self.assertEqual(emulator.read("main", 0x184B40, 0x1800), data[:0x1800])
            emulator.patch(0x8000, data)
        offsets = [line.split()[1] for line in self.bench.orders() if line.startswith("patch")]
        self.assertEqual(offsets, ["12000", "8000", "c000", "10000"])

    def test_the_save_is_read_at_the_held_instant_and_bounded(self):
        with Emulator(self.bench.driver, "x") as emulator:
            emulator.give_file("open", self.bench.rom)
            emulator.ask("boot")
            emulator.ask(load_instants().order())
            emulator.write("save", 0, b"later")
            self.assertEqual(session.snapshot(emulator, "rest-")["save"], bytes(512))
            self.assertEqual(session.snapshot(emulator)["save"][:5], b"later")
            for bounds in ((513, 1024), (1, 511)):
                with (
                    mock.patch.object(session, "SAVE_SIZES", bounds),
                    self.assertRaisesRegex(Refused, "a save of 512 bytes"),
                ):
                    session.snapshot(emulator)

    def test_the_protocol_is_described_for_who_writes_a_driver(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(cli.main(["protocol"]), 0)
        for order in ("open", "patch", "save", "boot", "load-state", "step", "keys", "touch",
                      "read", "write", "picture", "info", "await", "held", "trace", "writes", "pace",
                       "turns", "quit"):
            self.assertRegex(out.getvalue(), rf"(?m)^  {order} ?")

    def test_record_gives_the_same_fingerprints_twice(self):
        path, pictures = self.bench.store(fabric.scene()), self.bench.directory / "pictures"
        first = self.run_cli("record", path, "--json", "--pictures", pictures)
        self.assertEqual(first, self.run_cli("record", path, "--json"))
        self.assertEqual((first[0], len(json.loads(first[1])["checkpoints"])), (0, 6))
        self.assertEqual(len(list(pictures.iterdir())), 6)
        status, _, errors = self.run_cli("record", path, "--pictures", path)
        self.assertEqual(status, 1)
        self.assertIn("made-up.json: cannot be written", errors)

    def test_a_captured_state_holds_the_three_memories(self):
        path, states = self.settled(), self.bench.directory / "states"
        for _ in range(2):
            self.assertEqual(self.run_cli("capture", path, "--name", "one")[0], 0)
        sizes = {one.name: one.stat().st_size for one in (states / "one").iterdir()}
        del sizes["state.json"]
        self.assertEqual(sizes, {"main.bin": 4 << 20, "itcm.bin": 32 << 10, "dtcm.bin": 16 << 10})
        itcm, dtcm = ((states / f"one/{name}.bin").read_bytes() for name in ("itcm", "dtcm"))
        self.assertEqual(itcm[:fabric.FAST_SIZE], fabric.filler(2, fabric.FAST_SIZE))
        self.assertEqual(dtcm[:fabric.DATA_SIZE], fabric.filler(3, fabric.DATA_SIZE))
        main = (states / "one/main.bin").read_bytes()
        self.assertEqual(main[:0xB68], fabric.program(b"")[:0xB68])
        self.assertEqual(int.from_bytes(main[fabric.SCORE - fabric.MAIN:][:4], "little"), 15)
        told = json.loads((states / "one/state.json").read_text())
        self.assertEqual(told["modules"], ["arm9", "arm9-itcm", "overlay1"])
        self.assertEqual((told["schema"], told["rom"]), (1, fabric.digest(fabric.rom())))
        self.assertEqual(told["origin"]["frames"], 15)
        self.assertEqual([one.name for one in states.iterdir()], ["one"])

    def test_a_state_is_captured_at_the_end_of_a_step(self):
        path = self.settled()
        score = slice(fabric.SCORE - fabric.MAIN, fabric.SCORE - fabric.MAIN + 4)
        for after, expected in ((0, 0), (5, 0), (15, 0), (4, 1), (16, 1)):
            status = self.run_cli("capture", path, "--name", f"at-{after}", "--after", after)[0]
            self.assertEqual(status, expected, after)
            if not expected:
                main = (self.bench.directory / f"states/at-{after}/main.bin").read_bytes()
                shown = main[score], main[fabric.TICKS - fabric.MAIN:][:4]
                frame = 1000 + after if after else 0
                self.assertEqual(shown, (after.to_bytes(4, "little"), frame.to_bytes(4, "little")))

    def test_a_capture_checks_a_last_checkpoint_that_comes_to_rest_later(self):
        self.bench.fault("both")
        document = fabric.scene()
        out = self.run_cli("record", self.bench.store(document), "--json")[1]
        expected = [one["expected"] for one in json.loads(out)["checkpoints"]]
        for last, status in (("0" * 64, 1), (expected[-1], 0)):
            path = self.bench.store(document | {"expected": [*expected[:-1], last]})
            self.assertEqual(self.run_cli("capture", path, "--name", "one")[0], status)
            self.assertEqual((self.bench.directory / "states/one").exists(), not status)

    def test_a_capture_neither_overwrites_nor_leaves_its_directory(self):
        path, held = self.settled(), self.bench.directory / "states/one"
        held.mkdir(parents=True)
        for name, reason in (("one", "holds another"), ("../one", "a name"), ("One", "a name")):
            status, _, errors = self.run_cli("capture", path, "--name", name)
            self.assertEqual(status, 1)
            self.assertIn(reason, errors)
        self.assertEqual(list(held.iterdir()), [])

    def test_a_trace_lists_who_writes_and_says_what_it_lost(self):
        drifted = self.run_cli("trace", self.bench.store(fabric.scene()), "--address", "0x02100000")
        self.assertEqual(drifted[:2], (1, ""))
        self.assertIn("does not show what is expected", drifted[2])
        path = self.settled()
        status, out, _ = self.run_cli("trace", path, "--address", "0x02100000", "--json")
        told = json.loads(out)
        found = status, len(told["writes"]), told["writes"][0]["pc"]
        self.assertEqual(found, (0, 26, "0x02000100"))
        self.assertEqual({one["source"] for one in told["writes"]}, {"arm9", "arm7"})
        self.assertNotIn("value", told["writes"][0])
        self.bench.fault("dropped")
        self.assertEqual(self.run_cli("trace", path, "--address", "0x02100000")[0], 1)
        self.assertEqual(self.run_cli("trace", path, "--address", "0x04000000")[0], 1)
        nothing = self.run_cli("trace", path, "--address", "0x02100000", "--bytes", "0")
        self.assertEqual(nothing[0], 2)
