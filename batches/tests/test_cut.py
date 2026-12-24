from __future__ import annotations

import unittest

from batching.cut import ALONE, MOST_BYTES, MOST_FUNCTIONS, PILOT, cut_of
from batching.errors import Refused
from batching.gamemap import GameMap
from batching.levels import levels_of
from batching.order import BATTLE, CALLS, late_models, ordered
from batching.tables import plan_document, plan_table
from tests.sample import Sample

START = 0x02184B40
ARM9 = 0x02000000


class Levels(unittest.TestCase):
    def test_a_caller_stands_above_everything_it_calls(self) -> None:
        self.assertEqual(levels_of({"a": ["b", "c"], "b": ["c"], "c": []}), {"c": 0, "b": 1, "a": 2})

    def test_a_cycle_has_one_level_whatever_the_order(self) -> None:
        calls = {"a": ["b"], "b": ["a", "leaf"], "leaf": [], "top": ["a"]}
        expected = {"leaf": 0, "a": 1, "b": 1, "top": 2}
        self.assertEqual(levels_of(calls), expected)
        self.assertEqual(levels_of(dict(reversed(calls.items()))), expected)

    def test_a_long_chain_does_not_exhaust_the_stack(self) -> None:
        self.assertEqual(levels_of({rank: [rank + 1] if rank < 9999 else [] for rank in range(10000)})[0], 9999)


class Slices(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)

    def fill(self, sizes: list[int], **more: object) -> list[tuple[str, int]]:
        places, at = [], START
        for size in sizes:
            places.append(self.sample.function("overlay1", at, size, **more))
            at += size
        return places

    def test_every_function_is_in_one_batch_and_the_ranges_are_apart(self) -> None:
        places = self.fill([1000, 1500, 2000, 400, 3000, 8, 8, 1200, 2048, 1360, 4])
        batches = self.sample.cut().batches
        self.assertEqual([place for batch in batches for place in batch.places], places)
        self.assertEqual([len(batch.functions) for batch in batches], [3, 1, 1, 4, 2])
        self.assertTrue(all(batch.size <= MOST_BYTES for batch in batches))

    def test_a_body_above_the_limit_is_alone_and_one_at_the_limit_is_not(self) -> None:
        self.fill([8, ALONE, 8, ALONE + 4, 8])
        self.assertEqual([len(batch.functions) for batch in self.sample.cut().batches], [3, 1, 1])

    def test_a_repeated_body_counts_once_and_names_the_first(self) -> None:
        places = self.fill([1600] * 6, body="same")
        cut = self.sample.cut()
        self.assertEqual([batch.distinct for batch in cut.batches], [1600])
        self.assertEqual(cut.models, dict.fromkeys(places[1:], places[0]))
        self.assertEqual([each.place for each in cut.group(places[3])], places)

    def test_small_bodies_stop_at_the_number_of_functions(self) -> None:
        self.fill([4] * (MOST_FUNCTIONS + 1))
        self.assertEqual([len(batch.functions) for batch in self.sample.cut().batches], [MOST_FUNCTIONS, 1])

    def test_one_signature_and_two_sizes_are_refused(self) -> None:
        self.fill([8, 12], body="same")
        with self.assertRaisesRegex(Refused, "share a signature"):
            self.sample.cut()

    def test_the_pilot_leaves_the_other_slices(self) -> None:
        places = self.fill([8, 12, 16])
        self.sample.pilot.write_text(f"overlay1 {places[1][1]:#010x}\n")
        found = {batch.name: batch.places for batch in self.sample.cut().batches}
        self.assertEqual(found, {PILOT: [places[1]], f"overlay1-{START:#010x}": [places[0], places[2]]})

    def test_the_batches_hold_the_whole_scope_once(self) -> None:
        places = self.fill([8, 12, 3000, 16, 2052, 20, 24])
        self.sample.pilot.write_text("".join(f"overlay1 {at:#010x}\n" for _, at in places[1:6:2]))
        cut = self.sample.cut()
        self.assertEqual(cut.batch(PILOT).places, places[1:6:2])
        self.assertEqual(sorted(place for batch in cut.batches for place in batch.places), sorted(cut.scope.functions))
        self.assertEqual(sum(batch.size for batch in cut.batches), sum(each.size for each in cut.scope.functions.values()))

    def test_a_wrong_pilot_names_its_line(self) -> None:
        places = self.fill([8, 12])
        rows = [f"overlay1 {at:#010x}\n" for _, at in places]
        for text, cause in (
            (rows[1] + rows[0], "pilot.txt:2: .*order"),
            (rows[0] * 2, "pilot.txt:2: .*order"),
            ("overlay1 2184b40\n", "pilot.txt:1: write"),
            ("overlay1 0x02184b44\n", "pilot.txt:1: .*not a function"),
            (rows[0].strip(), "pilot.txt:1: no line break"),
        ):
            self.sample.pilot.write_text(text)
            with self.subTest(text), self.assertRaisesRegex(Refused, cause):
                self.sample.cut()


class Origins(unittest.TestCase):
    def setUp(self) -> None:
        self.sample = Sample(self)

    def test_a_function_without_origin_is_doubtful_between_two_of_the_game(self) -> None:
        origins = ["unknown", "game", "unknown", "unknown", "game", "unknown", "sdk", "unknown", "game", "library"]
        for rank, origin in enumerate(origins):
            self.sample.function("arm9", ARM9 + 8 * rank, origin=origin)
        cut = self.sample.cut()
        self.assertEqual(sorted(cut.scope.doubtful), [("arm9", ARM9 + 16), ("arm9", ARM9 + 24)])
        self.assertEqual([(at - ARM9) // 8 for _, at in cut.batches[0].places], [1, 2, 3, 4, 8])

    def test_the_scattered_module_guesses_nothing(self) -> None:
        for rank, origin in enumerate(("game", "unknown", "game")):
            self.sample.function("overlay2", START + 8 * rank, origin=origin)
        cut = self.sample.cut()
        self.assertEqual((len(cut.scope.functions), len(cut.scope.doubtful)), (2, 0))

    def test_what_the_plan_does_not_settle_is_told(self) -> None:
        sample = self.sample
        left = [sample.function("overlay2", START + 8 * rank, origin="unknown") for rank in range(2)]
        sample.function("overlay2", START + 16)
        sample.function("arm9", ARM9, calls=[left[1], (None, START)])
        sample.function("arm9", ARM9 + 8, origin="unknown")
        sample.function("arm9", ARM9 + 16)
        cut = sample.cut()
        lines = plan_table(cut, cut.batches)
        for expected in (
            "doubtful in arm9-0x02000000: arm9 0x02000008",
            "arm9 0x02000000 calls 0x02184b40 in an overlay that the map does not name",
            "without origin, left out of overlay2: 2 functions, 16 bytes, 1 called from the batches",
            "  overlay2 0x02184b48, called by arm9 0x02000000",
        ):
            with self.subTest(expected):
                self.assertIn(expected, lines)
        self.assertEqual(plan_document(cut, cut.batches, CALLS, {})["without_origin"], [{
            "module": "overlay2", "functions": 2, "bytes": 16,
            "called": [{"module": "overlay2", "address": "0x02184b48", "callers": [{"module": "arm9", "address": "0x02000000"}]}],
        }])

    def test_thumb_code_and_an_empty_map_are_refused(self) -> None:
        with self.assertRaisesRegex(Refused, "no function of the game"):
            self.sample.cut()
        self.sample.function("arm9", ARM9, mode="thumb")
        with self.assertRaisesRegex(Refused, "Thumb"):
            self.sample.cut()


class Orders(unittest.TestCase):
    def setUp(self) -> None:
        sample = self.sample = Sample(self)
        self.needed = sample.function("arm9", ARM9, 2052)
        sample.function("arm9", ARM9 + 2052, 2052)
        sample.function("overlay1", START, 2052, calls=[self.needed, ("overlay1", START + 2052)])
        sample.function("overlay1", START + 2052, 2052)
        sample.function("overlay0", START, 2052)

    def names(self, order: str) -> list[str]:
        return [batch.name for batch in ordered(self.sample.cut(), order)]

    def test_the_battle_comes_first_with_what_it_calls(self) -> None:
        battle, calls = self.names(BATTLE), self.names(CALLS)
        first = ["arm9-0x02000000", "overlay1-0x02185344"]
        self.assertEqual(battle, [*first, "overlay1-0x02184b40", "arm9-0x02000804", "overlay0-0x02184b40"])
        self.assertEqual(calls, [*first, "arm9-0x02000804", "overlay0-0x02184b40", "overlay1-0x02184b40"])

    def test_a_model_that_comes_later_is_told(self) -> None:
        self.sample.function("overlay1", START + 4104, 2052, body="twin")
        self.sample.function("overlay2", START, 2052, body="twin")
        cut = self.sample.cut()
        ranked = ordered(cut, CALLS)
        self.assertFalse(any(late_models(cut, ranked).values()))
        self.assertEqual(late_models(cut, ranked[::-1])["overlay2-0x02184b40"], ["overlay1-0x02185b48"])


class Maps(unittest.TestCase):
    def test_a_broken_map_names_its_file(self) -> None:
        sample = Sample(self)
        sample.function("arm9", ARM9)
        sample.save()
        path = sample.map / "arm9/facts.json"
        good = path.read_text()
        for text, cause in (
            ("{", "facts.json:1: not JSON"),
            ("[]", "first schema"),
            (good.replace('"size": 8, "mode"', '"size": 0, "mode"'), "size of a function"),
            (good.replace('"0x02000000", "size": 8, "mode"', '"2000000", "size": 8, "mode"'), "not an address"),
            ("[" * 100000, "nested too deeply"),
        ):
            path.write_text(text)
            with self.subTest(text[:20]), self.assertRaisesRegex(Refused, cause):
                cut_of(GameMap(sample.map), sample.pilot)

    def test_functions_that_overlap_are_refused(self) -> None:
        sample = Sample(self)
        sample.function("arm9", ARM9, 12)
        sample.function("arm9", ARM9 + 8, 8)
        with self.assertRaisesRegex(Refused, "overlaps"):
            sample.cut()
