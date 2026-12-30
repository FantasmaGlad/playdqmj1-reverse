import json
from pathlib import Path

from player import cli
from player.errors import Refused
from player.pace import Behind, Counters, Pace, Turn, Unended, behind, load_pace, slowest, unpaired
from player.scene import load
from player.suite import share, shared
from tests import fabric
from tests.played import PlayBench
from tests.test_documents import LIBRARY, Bench

FULL = 560_190


def pace(*turns, unended=None):
    return Pace([Turn(frame, 2, elapsed, 0, 0) for frame, elapsed in turns], unended)


def steady(*late):
    elapsed = dict.fromkeys(range(8, 33, 2), 2) | dict(late)
    return pace(*sorted(elapsed.items()))


class CountersTest(Bench):
    def read(self, **changes):
        document = {"schema": 1, "elapsed": {"address": "0x02000010", "proof": "Because."},
                    "wanted": {"address": "0x02000014", "proof": "Because."}}
        return load_pace(self.bench.store(document | changes, "pace"))

    def test_the_known_counters_are_those_of_the_main_loop(self):
        self.assertEqual(load_pace(), Counters(0x0209A348, 0x0209A754))
        self.assertEqual(self.read().order(), "pace 02000010 02000014")

    def test_a_faulty_counter_is_refused(self):
        for address, proof, reason in (
            ("0x02000012", "Because.", "a whole word"), ("0x027e0000", "Because.", "a whole word"),
            ("0x02000014", "Because.", "at the same place"), ("0x02000010", "", "expected a text"),
        ):
            with self.assertRaisesRegex(Refused, reason):
                self.read(elapsed={"address": address, "proof": proof})


class LostTest(Bench):
    def test_a_picture_is_lost_past_what_the_game_wants(self):
        one = Pace([Turn(10, 2, 2, 0, 0), Turn(13, 2, 3, 2, 0), Turn(14, 1, 1, 0, 0),
                    Turn(16, 1, 2, 1, 0), Turn(17, 0, 1, 0, 0)])
        self.assertEqual(one.lost(), {13: 1, 16: 1})

    def test_a_turn_that_does_not_end_loses_its_pictures(self):
        self.assertEqual(pace((10, 2), unended=Unended(19, 2, 9)).lost(), {19: 7})

    def test_a_counter_that_stands_still_hides_nothing(self):
        self.assertEqual(pace((10, 2), unended=Unended(20, 2, 0)).lost(), {20: 7})
        self.assertEqual(pace((10, 2), (20, 2)).lost(), {20: 7})
        self.assertEqual(pace((10, 2), (13, 2)).lost(), {})

    def test_the_margin_is_what_is_left_before_the_refresh_waited_for(self):
        self.assertEqual(Turn(1, 2, 2, 0, FULL // 2).margin, 1.5)
        self.assertEqual(Turn(1, 2, 2, 2, FULL // 2).margin, -0.5)
        self.assertEqual(Turn(1, 0, 1, 0, 0).margin, 1)
        turns = [Turn(2 * k, 2, 2, 0, k * FULL // 10) for k in range(1, 4)]
        found = Pace([*turns, Turn(20, 2, 14, 13, 0)]).margins()
        self.assertEqual([round(value, 6) for value in found], [1.8, 1.7])
        self.assertIsNone(Pace().margins())

    def test_the_slowest_turn_is_compared_with_the_same_turn(self):
        original = Pace([Turn(2, 2, 2, 0, 0), Turn(4, 2, 2, 0, FULL // 2), Turn(9, 2, 2, 0, 0)])
        other = Pace([Turn(2, 2, 2, 0, FULL // 10), Turn(4, 2, 2, 1, 0), Turn(6, 2, 2, 1, FULL)])
        self.assertEqual(slowest(original, other), (6, 2.0))
        self.assertIsNone(slowest(original, Pace()))

    def test_a_loss_stays_when_the_next_turn_opens_at_the_same_picture(self):
        self.assertEqual(pace((8, 2), (11, 3), unended=Unended(11, 2, 0)).lost(), {11: 1})

    def test_each_turn_is_compared_with_the_same_turn(self):
        slow = steady((10, 3), (20, 5), (30, 3))
        for original, other, expected in (
            (slow, slow, None), (steady((10, 2)), steady((10, 3)), Behind(2, 10, 1, 1)),
            (steady((10, 3)), steady((10, 2)), None),
            (steady((12, 3)), steady((10, 3)), Behind(2, 10, 1, 1)),
            (steady((10, 125)), steady((10, 124), (20, 3)), Behind(7, 20, 1, 1)),
            (steady((10, 125)), steady((10, 100), (20, 3)), Behind(7, 20, 1, 1)),
            (steady((12, 3)), steady((12, 4), (30, 4)), Behind(3, 12, 3, 2)),
            (pace((8, 2)), pace((8, 2), (11, 3)), Behind(2, 11, 1, 1)),
            (pace((8, 2)), pace((8, 2), unended=Unended(16, 2, 8)), Behind(2, 16, 6, 1)),
            (pace((8, 9), (10, 2)), pace((8, 9)), None),
        ):
            self.assertEqual(behind(original, other), expected)

    def test_turns_that_do_not_pair_are_named(self):
        four = Pace([Turn(8, 2, 2, 0, 0), Turn(12, 4, 4, 0, 0), Turn(16, 4, 4, 0, 0)])
        self.assertEqual(unpaired(steady((10, 3)), steady()), [])
        self.assertEqual(unpaired(pace((8, 2), (10, 2)), four), [
            "pictures that turn 2 wants, at picture 12: 2, then 4",
            "turns ended by the main loop: 2, then 3"])

    def test_the_largest_counter_is_counted_at_once(self):
        flooded = pace((8, 2), (10, 0xFFFFFFFF))
        self.assertEqual(behind(steady(), flooded), Behind(2, 10, 0xFFFFFFFD, 1))
        self.assertIsNone(behind(flooded, flooded))


class PlayedPaceTest(PlayBench):
    def test_a_rom_as_fast_as_the_original_passes(self):
        status, told, _ = self.compare()
        self.assertEqual((status, told["behind"]), (0, None))
        one, other = told["pace"]["original"], told["pace"]["other"]
        self.assertEqual(one, other)
        self.assertEqual((one["turns"], one["lost"], one["lost_at"]), (11, 0, []))
        self.assertEqual(one["median_margin"], round(2 - 100_000 / FULL, 4))

    def test_one_picture_lost_more_refuses_the_rom_and_is_named(self):
        self.bench.fault("lost", 1007)
        path, built = self.settled(), self.bench.build()
        status, told, _ = self.run_cli("compare", path, "--built", built)
        self.assertEqual(status, 1)
        self.assertTrue(told.startswith("made-up SLOWER "), told)
        self.assertIn("  pictures lost: 0, then 1;", told)
        line = "  made-up loses 1 picture more than the original, at turn 4, picture 1009\n"
        self.assertIn(line, told)

    def test_the_pictures_that_the_original_loses_are_not_faults(self):
        self.bench.fault("both-lose", 1007)
        status, told, _ = self.compare()
        found = tuple(told["pace"][name]["lost"] for name in ("original", "other"))
        self.assertEqual((status, told["verdict"], found), (0, "equal", (1, 1)))

    def test_a_picture_gained_does_not_pay_for_one_lost_in_another_turn(self):
        self.bench.fault("shifted", 1007)
        path, built = self.settled(), self.bench.build()
        status, told, _ = self.run_cli("compare", path, "--built", built)
        self.assertEqual(status, 1)
        self.assertTrue(told.startswith("made-up SLOWER "), told)
        self.assertIn("  pictures lost: 1, then 1;", told)
        self.assertRegex(told, "  made-up loses 1 picture more than the original, "
                               r"at turn \d+, picture 101\d\n")

    def test_turns_that_differ_are_refused_and_named(self):
        for kind, reason in (
            ("wanting", r"pictures that turn \d+ wants, at picture 100\d: 2, then 4"),
            ("hurried", r"turns ended by the main loop: \d+, then \d+"),
        ):
            self.bench.fault(kind, 1005)
            path, built = self.settled(), self.bench.build()
            status, told, _ = self.run_cli("compare", path, "--built", built)
            self.assertEqual(status, 1, kind)
            self.assertTrue(told.startswith("made-up UNPAIRED "), told)
            self.assertRegex(told, f"  made-up does not keep the turns of the original, {reason}\n")

    def test_a_loop_that_stops_is_refused(self):
        for kind in ("hung", "stopped"):
            self.bench.fault(kind, 1009)
            status, told, _ = self.compare()
            self.assertEqual((status, told["verdict"]), (1, "SLOWER"), kind)
            self.assertGreater(told["behind"]["pictures"], 5)

    def test_a_loop_never_seen_proves_nothing(self):
        self.bench.fault("loopless")
        status, told, _ = self.compare()
        self.assertEqual((status, told["verdict"]), (1, "MUTE"))
        self.assertEqual(told["mute"], ["the main loop of the game never ended a turn"])

    def test_a_loop_never_seen_on_one_rom_is_slower_and_proves_nothing(self):
        self.bench.fault("hung")
        status, told, _ = self.compare()
        self.assertEqual((status, told["verdict"]), (1, "SLOWER"))
        self.assertEqual(told["mute"], ["the main loop of the game never ended a turn"])

    def test_a_smaller_margin_is_told_before_a_picture_is_lost(self):
        self.bench.fault("slow", 1002)
        path, built = self.settled(), self.bench.build()
        status, told, _ = self.run_cli("compare", path, "--built", built)
        self.assertEqual(status, 0)
        self.assertIn("pictures lost: 0, then 0; margin of the main loop, in pictures: "
                      "median 1.8215, then 1.4645, worst 1.8215, then 1.4645\n", told)
        self.assertIn("slows down most gives up 0.3570 pictures of margin, at picture ", told)

    def test_an_unsure_count_of_turns_is_a_fault(self):
        for kind, reason in (
            ("untold", "turns: unreadable reply"), ("overrun", "turns, 1 dropped"),
            ("miscounted", "1 turns, 0 dropped, 0 told|2 turns, 0 dropped, 1 told"),
            ("astray", "a turn out of the frames"), ("backward", "a turn out of the frames"),
            ("disordered", "a turn out of the frames"),
            ("flooded", "4294967295 refreshes counted since the last turn, the console has drawn"),
        ):
            self.bench.fault(kind, 1005)
            status, told, errors = self.compare()
            self.assertEqual((status, told), (1, {}), kind)
            self.assertRegex(errors, reason)


class SuiteTest(PlayBench):
    def scenes(self, *lengths):
        for index, frames in enumerate(lengths):
            steps = [{"frames": frames, "record": True}]
            yield self.settled(fabric.scene(f"scene-{index}", steps=steps, expected=["0" * 64]))

    def test_every_scene_is_in_one_share(self):
        paths = sorted(LIBRARY.glob("*.json"))
        for count in (1, 3):
            parts = [shared(paths, which, count) for which in range(1, count + 1)]
            self.assertEqual(sorted(path for part in parts for path in part), paths)
        frames = [sum(load(path).frames for path in part) for part in parts]
        self.assertLess(max(frames), 1.3 * min(frames))

    def test_a_share_is_one_part_of_several(self):
        self.assertEqual((share("1/1"), share("3/3")), ((1, 1), (3, 3)))
        for text in ("0/3", "4/3", "1", "1/0", "1/17", "a/b", "1/3 "):
            with self.assertRaises(ValueError):
                share(text)

    def test_a_suite_judges_each_scene(self):
        paths = list(self.scenes(4, 6, 12))
        built = self.bench.build()
        status, out, errors = self.run_cli("suite", *paths, "--built", built)
        self.assertEqual((status, errors), (0, ""))
        self.assertIn("scenes=3 equal=3 refused=0\n", out)
        self.assertEqual(out.count("  functions written="), 3)
        self.bench.fault("lost", 1009)
        status, out, _ = self.run_cli("suite", *paths, "--built", built, "--json")
        told = json.loads(out)
        self.assertEqual((status, len(told["scenes"])), (1, 3))
        digest = fabric.digest(built.read_bytes())
        self.assertEqual([one["built"] for one in told["scenes"]], [digest] * 3)
        self.assertTrue(all(one["functions"] for one in told["scenes"]))
        first = told["scenes"][0]
        self.assertEqual((first["scene"], first["verdict"]), ("scene-2", "SLOWER"))

    def test_a_scene_refused_does_not_hide_the_others(self):
        paths = list(self.scenes(4, 6))
        paths[1].write_text(paths[1].read_text().replace('"expected": ["', '"expected": ["0', 1)
                            .replace(json.loads(paths[1].read_text())["expected"][0], "f" * 63))
        status, out, errors = self.run_cli("suite", *paths, "--built", self.bench.build())
        self.assertEqual(status, 1)
        self.assertIn("does not show what is expected", errors)
        self.assertIn("scenes=2 equal=1 refused=1\n", out)

    def test_an_unreadable_scene_is_refused_in_one_share_and_hides_no_other(self):
        paths = list(self.scenes(4, 6))
        broken = self.bench.directory / "broken.json"
        broken.write_text("{")
        built = self.bench.build()
        status, out, errors = self.run_cli("suite", broken, *paths, "--built", built)
        self.assertEqual(status, 1)
        self.assertIn("scenes=3 equal=2 refused=1\n", out)
        self.assertRegex(errors, r"^error: broken: .*broken\.json")
        parts = [shared([broken, *paths], which, 2) for which in (1, 2)]
        self.assertEqual(sorted(path for part in parts for path in part), sorted([broken, *paths]))

    def test_a_flooded_counter_refuses_its_scene_and_hides_no_other(self):
        paths = list(self.scenes(4, 40))
        built = self.bench.build()
        self.bench.fault("flooded", 1030)
        status, out, errors = self.run_cli("suite", *paths, "--built", built)
        self.assertEqual(status, 1)
        self.assertRegex(errors, "^error: scene-1: .*4294967295 refreshes counted")
        self.assertIn("scenes=2 equal=1 refused=1\n", out)

    def test_an_empty_share_is_a_wrong_usage(self):
        paths = list(self.scenes(4))
        built = self.bench.build()
        status, _, errors = self.run_cli("suite", *paths, "--built", built, "--share", "2/3")
        self.assertEqual((status, errors), (cli.USAGE, "error: this share holds no scene\n"))
        self.assertTrue(Path(built).exists())
