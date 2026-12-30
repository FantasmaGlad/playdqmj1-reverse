from __future__ import annotations

import json
import os
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from batching import launch as launches
from batching.cut import cut_of
from batching.errors import Late, Misused, Refused
from batching.files import read_bytes, write_whole
from batching.folder import CARD, FAULTS_LATER
from batching.launch import Outcome, bounded, launch
from batching.prover import Prover
from tests.desk import START, Desk
from tests.needs import tools_only


class Launches(unittest.TestCase):
    def test_nothing_survives_a_command_that_is_stopped(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            mark = Path(name) / "group"
            with self.assertRaisesRegex(Refused, "stopped after 2 seconds"):
                launch(["sh", "-c", f"echo $$ > {mark}; sleep 600 & sleep 600"], seconds=2)
            self.assertTrue(self.is_gone(int(mark.read_text())))

    def is_gone(self, group: int) -> bool:
        for _ in range(1000):
            try:
                os.killpg(group, 0)
            except ProcessLookupError:
                return True
            time.sleep(0.01)
        os.killpg(group, signal.SIGKILL)
        return False

    def test_a_file_is_replaced_whole_or_left_alone(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            path = Path(name) / "card"
            write_whole(path, "before")
            with mock.patch.object(Path, "replace", side_effect=OSError("cut")), self.assertRaises(OSError):
                write_whole(path, "after")
            self.assertEqual(path.read_text(), "before")

    def test_an_output_and_a_file_have_a_limit(self) -> None:
        with mock.patch.object(launches, "LARGEST_OUTPUT", 4), self.assertRaisesRegex(Refused, "printed more than 4 bytes"):
            launch(["echo", "too long"])
        self.assertEqual(launch(["echo", "ok"]).output, "ok\n")
        with self.assertRaisesRegex(Refused, "larger than 4 bytes"):
            read_bytes(Path(__file__), 4)

    def test_an_alarm_never_outlives_its_command(self) -> None:
        before = signal.getsignal(signal.SIGALRM)
        with bounded(60, Path("work")):
            self.assertGreater(signal.getitimer(signal.ITIMER_REAL)[0], 0)
        try:
            self.assertEqual(signal.getitimer(signal.ITIMER_REAL)[0], 0)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
        self.assertIs(signal.getsignal(signal.SIGALRM), before)

    def test_a_command_that_is_missing_is_named(self) -> None:
        with self.assertRaisesRegex(Refused, "no-such-program: cannot be run"):
            launch(["no-such-program"])


@tools_only
class Answers(Desk):
    def refused(self, cause: str, **script: Any) -> None:
        with self.assertRaisesRegex(Refused, cause):
            self.sample.prover(**script).prove(self.sample.tree, ["one", "two"], 60)

    def test_a_verdict_goes_through_as_it_is(self) -> None:
        found = self.sample.prover(verdicts={"one real": "PARTIAL"}).prove(self.sample.tree, ["one"], 60)
        self.assertEqual({each.mode: each.word for each in found}, {"simulated": "equal", "strict": "equal", "real": "PARTIAL"})

    def test_an_answer_that_contradicts_itself_is_refused(self) -> None:
        self.refused("answers beside the question", answers=1)
        self.refused("against its own verdicts", exit=1)
        self.refused("against its own verdicts", verdicts={"one real": "DIVERGES"}, exit=0)
        self.refused("unknown verdict 'fine'", verdicts={"one real": "fine"})
        self.refused("exit status 2", exit=2)
        with self.assertRaisesRegex(Refused, "against its own remarks"):
            self.sample.prover(stale=["one: old"], exit=0).check(self.sample.tree)
        with self.assertRaisesRegex(Refused, "against its own list"):
            self.sample.prover(missing=["one: no"], exit=0).record(self.sample.tree, ["one"])

    def test_the_bench_is_given_less_time_than_its_command(self) -> None:
        document = json.dumps({"schema": 1, "reports": [{"name": "one", "mode": "real", "verdict": "equal", "reasons": []}]})
        for within, inside in ((40, "30.0"), (200, "170.0")):
            with mock.patch("batching.prover.launch", return_value=Outcome(0, document, "")) as launched:
                self.sample.prover().prove(self.sample.tree, ["one"], within, ("real",))
            command, seconds = launched.call_args.args[0], launched.call_args.kwargs["seconds"]
            with self.subTest(within):
                self.assertEqual((command[command.index("--within") + 1], seconds), (inside, within))

    def test_the_time_of_a_proof_holds_its_margin(self) -> None:
        prover = self.sample.prover(sleeps={"prove": 60})
        started = time.monotonic()
        with self.assertRaises(Late):
            prover.prove(self.sample.tree, ["one"], 2)
        self.assertLess(time.monotonic() - started, 4)

    def test_a_bench_that_falls_or_is_missing_is_refused(self) -> None:
        program = self.sample.script()
        program.write_text("import sys\nsys.exit(1)\n")
        prover = Prover(program, self.sample.map, None, None, 1)
        with self.assertRaisesRegex(Refused, "no document"):
            prover.prove(self.sample.tree, ["one"], 60)
        with self.assertRaises(Misused):
            Prover(self.sample.root / "none.py", self.sample.map, None, None, 1)


@tools_only
class Folders(Desk):
    def test_a_folder_holds_the_tree_and_a_page_for_each_function(self) -> None:
        folder = self.create(0)
        pages = sorted(path.name for path in (folder.root / "read").iterdir())
        self.assertEqual(pages, ["index.txt", f"overlay1-{START:#010x}.txt"])
        self.assertIn(f"{(folder.root / 'read' / pages[1]).stat().st_size} ", (folder.root / "read/index.txt").read_text())
        self.assertEqual(folder.changed(), [])
        with self.assertRaisesRegex(Refused, "already there"):
            self.create(0)

    def test_a_creation_cut_short_is_done_again(self) -> None:
        self.sample.write("folders/work.partial/tree/old.c", "")
        folder = self.create(0)
        self.assertFalse((folder.root / "tree/old.c").exists())
        self.assertFalse(folder.root.with_name("work.partial").exists())

    def test_what_is_missing_is_named_until_nothing_is(self) -> None:
        folder, tree = self.create(0), "folders/work/tree"
        self.assertEqual([each.cause for each in folder.missing(self.sample.prover(), 60)], ["not written in C"])
        self.write(["one"], tree)
        self.assertEqual(folder.changed(), ["battle/one.c"])
        causes = [each.cause for each in folder.missing(self.sample.prover(verdicts={"one simulated": "SHORT"}), 60)]
        self.assertEqual(causes, ["simulated SHORT", FAULTS_LATER])
        script = {"verdicts": {"one mutants": "PARTIAL"}, "missing": ["one: no passing result for mutants"]}
        self.assertEqual([each.cause for each in folder.missing(self.sample.prover(**script), 60)], ["mutants PARTIAL"])
        self.assertEqual(folder.missing(self.sample.prover(**script), 60, has_faults=False), [])
        with self.assertRaisesRegex(Refused, "two: not written in C in this batch"):
            folder.missing(self.sample.prover(), 60, ["two"])
        causes = [each.cause for each in folder.missing(self.sample.prover(missing=["one: a prototype is refused"]), 60)]
        self.assertEqual(causes, ["evidence not written: a prototype is refused"])
        causes = [each.cause for each in folder.missing(self.sample.prover(remarks=[["RESULT", "take", "too narrow", True]]), 60)]
        self.assertEqual(causes, ["RESULT too narrow"])
        self.assertEqual(folder.missing(self.sample.prover(), 60), [])

    def test_a_function_still_to_write_stays_named_beside_a_proved_one(self) -> None:
        self.sample.pilot.write_text("".join(f"overlay1 {at:#010x}\n" for _, at in self.places[:2]))
        self.cut = cut_of(self.game, self.sample.pilot)
        self.names = [batch.name for batch in self.cut.batches]
        folder = self.create(0)
        self.write(["one"], "folders/work/tree")
        found = folder.missing(self.sample.prover(), 60)
        self.assertEqual([(each.name, each.cause) for each in found], [("two", "not written in C")])

    def test_a_card_written_by_hand_is_refused(self) -> None:
        folder = self.create(0)
        card = json.loads((folder.root / CARD).read_text())
        for change, cause in (
            ({"state": "proved"}, "state: a card holds no state"), ({"map": {}}, "another map"),
            ({"batch": self.names[1]}, "its functions are not those"), ({"schema": 2}, "not the card"),
        ):
            (folder.root / CARD).write_text(json.dumps(card | change))
            with self.subTest(change), self.assertRaisesRegex(Refused, cause):
                folder.batch()
