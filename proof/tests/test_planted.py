from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import unittest
from collections.abc import Callable
from multiprocessing.context import ForkProcess
from pathlib import Path
from unittest.mock import patch

from tests import test_commands
from tests.needs import bench_only

try:
    from bench import workers
    from bench.carried import digest_of
    from bench.cuts import CLOSING
    from bench.judge import Part
    from bench.mutants import REFUSED, SAME, Mutants
    from bench.partly import Glimpses
    from bench.pieces import Pieces
    from bench.search import Budget, Findings, Search
    from bench.watch import Coverage
except ModuleNotFoundError:
    Mutants = None

LINE = "\tvariable[1] = v %s variable[0] ? variable[0] : v;\n"
WHOLE = "extern int variable[2];\nint clamp(int v);\nint clamp(int v)\n{\n%s\treturn variable[1];\n}\n"


def answered(self, _name, _drawn, known, _end, work, batch) -> dict[int, str]:
    known |= {each.rank: REFUSED if work == self.judge else "[]" if each.rank == CLOSING else SAME for each in batch}
    return {}


@bench_only
class Proportion(unittest.TestCase):
    run_main = test_commands.Commands.run_main

    def setUp(self) -> None:
        test_commands.Commands.setUp(self)

    def report(self, lines: int, *arguments: str) -> dict:
        self.sample.ours(WHOLE % (LINE % ">" * lines))
        with patch.object(Mutants, "_answered", answered):
            return json.loads(self.run_main("mutants", "clamp", "--json", "--fresh", *arguments)[1])["reports"][0]

    def test_the_faults_follow_the_places(self) -> None:
        for lines, least, most in ((1, 1, 10), (12, 11, 59), (90, 60, 60)):
            report = self.report(lines)
            with self.subTest(lines=lines, places=report["sites"]):
                self.assertTrue(least <= report["refused"] <= most, report["refused"])
                self.assertEqual(report["refused"], min(max(10, -(-report["sites"] // 10)), 60, report["sites"]))
                self.assertEqual(report["verdict"], "equal", report["reasons"])

    def test_a_count_below_the_places_is_not_enough(self) -> None:
        report = self.report(12, "--count", "10")
        self.assertEqual((report["refused"], report["verdict"]), (10, "PARTIAL"))
        self.assertRegex(report["reasons"][-1], r"^10 faults judged, \d\d needed")


def faster(times: int, is_everywhere: bool = True) -> Callable[[], float]:
    clock, home = time.monotonic, os.getpid()
    return lambda: clock() * (times if is_everywhere or os.getpid() != home else 1)


def untimed(report: dict) -> dict:
    return {name: value for name, value in report.items() if name not in ("seconds", "held")}


@bench_only
class Halts(unittest.TestCase):
    run_main = test_commands.Commands.run_main

    def setUp(self) -> None:
        test_commands.Commands.setUp(self)
        self.results = self.sample.tree / "build/proof/results/arm9"

    def reports(self, action: str, *arguments: str) -> list[dict]:
        return json.loads(self.run_main(action, "clamp", "--json", *arguments)[1])["reports"]

    def test_a_clock_ten_times_faster_changes_no_proof(self) -> None:
        plan = ("--cases", "1500", "--seconds", "4", "--fresh", "--within", "100000")
        usual = [untimed(each) for each in self.reports("prove", *plan)]
        self.assertEqual({each["verdict"] for each in usual}, {"equal"})
        with patch("time.monotonic", faster(10)):
            self.assertEqual([untimed(each) for each in self.reports("prove", *plan)], usual)

    def test_a_faster_clock_makes_no_fault_survive(self) -> None:
        usual = untimed(self.reports("mutants", "--fresh")[0])
        self.assertGreater(usual["refused"], 0)
        with patch("time.monotonic", faster(1_000_000, is_everywhere=False)):
            self.assertEqual(untimed(self.reports("mutants", "--fresh")[0]), usual)

    def test_the_end_of_the_work_is_told(self) -> None:
        report = self.reports("prove", "--mode", "simulated", "--seconds", "0.001")[0]
        self.assertEqual((report["verdict"], report["halted"]), ("SHORT", "work"))
        self.assertGreater(report["work"], 0)

    def test_the_clock_that_stops_a_proof_is_told(self) -> None:
        for action in ("prove", "mutants"):
            report = self.reports(action, "--within", "0")[0]
            with self.subTest(action=action):
                self.assertEqual((report["verdict"], report["halted"], bool(report["left"])), ("WAITING", "clock", True))

    def test_a_long_function_is_played_up_to_the_cases_it_needs(self) -> None:
        judge = self.sample.judge()
        for work, least, most, halted in ((5_000, 300, 310, ""), (100, 1, 20, "work")):
            found = Search(judge.subject("clamp", "real"), 1).run(Budget(10_000, 1.0, work, enough=300))
            with self.subTest(work=work):
                self.assertEqual((least <= found.valid <= most, found.halted), (True, halted), found.valid)

    def test_a_process_stopped_from_outside_waits(self) -> None:
        def work(sent: int) -> int:
            os.kill(os.getpid(), sent)
            return sent

        told = {task: cause for task, _, cause in workers.each_apart(work, (signal.SIGKILL, signal.SIGTERM, signal.SIGABRT), 1)}
        self.assertEqual(list(told.values()), [workers.KILLED, workers.KILLED, "the process ended with code -6"])

    def test_nothing_starts_once_the_time_is_over(self) -> None:
        start = ForkProcess.start

        def slowly(process: ForkProcess) -> None:
            start(process)
            time.sleep(0.2)

        with patch.object(ForkProcess, "start", slowly):
            told = [(task, cause) for task, _, cause in workers.each_apart(str, range(4), 3, 0.0)]
            self.assertEqual(told, [(task, workers.LATE) for task in range(4)])
            self.assertEqual(sorted(answer for _, answer, _ in workers.each_apart(str, range(4), 3, 60.0)), ["0", "1", "2", "3"])

    def test_two_processes_write_the_same_reports(self) -> None:
        places = ("--map", self.sample.map, "--images", self.sample.images, "--states", self.sample.root / "states", "--tree", self.sample.tree)
        run, shown = Path(workers.__file__).parents[1] / "run.py", []
        for salt in ("1", "2"):
            told = []
            for action in (("prove", "--cases", "600"), ("mutants",)):
                command = [sys.executable, "-B", str(run), *action, "clamp", "--fresh", "--json", *map(str, places)]
                out = subprocess.run(command, capture_output=True, text=True, check=False, env={**os.environ, "PYTHONHASHSEED": salt}).stdout
                told.append(json.dumps([untimed(each) for each in json.loads(out)["reports"]]))
            shown.append(told)
        self.assertEqual(shown[0], shown[1])


@bench_only
class Apart(unittest.TestCase):
    run_main, reports = test_commands.Commands.run_main, Halts.reports
    PLAN = ("--mode", "simulated", "--cases", "600")

    def setUp(self) -> None:
        Halts.setUp(self)

    def pieces(self) -> dict[Path, bytes]:
        self.put({})
        found = {}
        for seed in (1, 2, 3, 4):
            report = self.reports("prove", *self.PLAN, "--seeds", str(seed))[0]
            self.assertEqual((report["verdict"], report["halted"], report["left"]), ("WAITING", "seeds", [each for each in (1, 2, 3, 4) if each != seed]))
            (path,) = self.results.glob("*.simulated.part-*.json")
            found[path] = path.read_bytes()
            path.unlink()
        return found

    def put(self, pieces: dict[Path, bytes]) -> None:
        for path in self.results.glob("*"):
            path.unlink()
        for path, content in pieces.items():
            path.write_bytes(content)

    def test_seeds_played_apart_conclude_without_playing(self) -> None:
        whole = self.reports("prove", *self.PLAN)[0]
        self.put(self.pieces())
        report = self.reports("prove", *self.PLAN, "--within", "0")[0]
        self.assertEqual((report["verdict"], untimed(report)), ("equal", untimed(whole)))
        self.assertEqual([path.name for path in self.results.glob("*")], ["0x02000000.simulated.json"])
        self.assertTrue(self.reports("prove", *self.PLAN)[0]["held"])

    def test_a_difference_found_apart_is_told(self) -> None:
        self.sample.ours(test_commands.CLAMP % "<")
        whole = self.reports("prove", *self.PLAN)[0]
        self.put(self.pieces())
        self.assertEqual(whole["verdict"], "DIVERGES")
        self.assertEqual(untimed(self.reports("prove", *self.PLAN, "--within", "0")[0]), untimed(whole))

    def test_a_spoiled_piece_is_played_again(self) -> None:
        pieces = self.pieces()
        first, second, *_ = pieces
        row = json.loads(pieces[second])
        negative = row["content"] | {"valid": -1}
        spoiled = {
            "cut": pieces[second][:-40], "digit": pieces[second].replace(b'"valid": 6', b'"valid": 7'), "empty": b"", "other seed": pieces[first],
            "list": b"[]", "deep": b"[" * 100_000, "count": json.dumps(row | {"content": negative, "digest": digest_of(negative)}).encode(),
        }
        for name, content in spoiled.items():
            self.assertNotEqual(content, pieces[second])
            self.put(pieces | {second: content})
            with self.subTest(name=name):
                code, out, told = self.run_main("prove", "clamp", *self.PLAN, "--json", "--within", "0")
                report = json.loads(out)["reports"][0]
                self.assertEqual((code, report["verdict"], report["left"]), (1, "WAITING", [2]))
                self.assertIn("part-2.json is ignored and played again", told)

    def test_a_piece_of_another_plan_or_code_is_played_again(self) -> None:
        pieces = self.pieces()
        self.put(pieces)
        self.assertEqual(self.reports("prove", "--mode", "simulated", "--cases", "601", "--within", "0")[0]["left"], [1, 2, 3, 4])
        self.sample.ours(test_commands.CLAMP % "<")
        self.assertEqual(self.reports("prove", *self.PLAN, "--within", "0")[0]["left"], [1, 2, 3, 4])
        self.sample.ours(test_commands.CLAMP % ">")
        self.assertEqual(self.reports("prove", *self.PLAN, "--within", "0")[0]["verdict"], "equal")

    def test_a_piece_is_held_for_its_whole_plan_alone(self) -> None:
        pieces, plan = Pieces(self.sample.bench()), {"seeds": [1], "cases": 600, "work": 10, "map": "first"}
        pieces.keep_piece("clamp", "simulated", plan, 1, Part(Findings(), Coverage(), set(), set(), 0, Glimpses()))
        self.assertIsNotNone(pieces.held_piece("clamp", "simulated", plan, 1))
        for name in plan:
            with self.subTest(name=name):
                self.assertIsNone(pieces.held_piece("clamp", "simulated", plan | {name: "other"}, 1))

    def test_missing_pieces_never_conclude(self) -> None:
        pieces = self.pieces()
        for path in pieces:
            self.put({each: content for each, content in pieces.items() if each != path})
            report = self.reports("prove", *self.PLAN, "--within", "0")[0]
            self.assertEqual((report["verdict"], len(report["left"])), ("WAITING", 1))

    def test_a_seed_out_of_the_plan_is_a_misuse(self) -> None:
        self.assertEqual(self.run_main("prove", *self.PLAN, "--seeds", "5")[0], 2)

    def test_vectors_of_a_part_of_the_plan_are_a_misuse(self) -> None:
        code, _, told = self.run_main("prove", *self.PLAN, "--seeds", "1", "--vectors", str(self.sample.root / "vectors"))
        self.assertEqual(code, 2)
        self.assertIn("run it without --seeds", told)

    def test_the_answers_of_a_wider_draw_change_no_other(self) -> None:
        whole = self.reports("mutants", "--count", "1")[0]
        self.put({})
        self.reports("mutants", "--count", "60")
        self.assertEqual(untimed(self.reports("mutants", "--count", "1")[0]), untimed(whole))

    def test_faults_planted_apart_give_the_same_report(self) -> None:
        whole = self.reports("mutants")[0]
        self.put({})
        shares: dict[Path, bytes] = {}
        for ranks in ("0:3", "3:99"):
            self.put({})
            report = self.reports("mutants", "--faults", ranks)[0]
            self.assertEqual((report["verdict"], report["halted"]), ("WAITING", "faults"))
            shares |= {path: path.read_bytes() for path in self.results.glob("*.faults.part-*.json")}
        self.put(shares)
        for _ in range(20):
            report = self.reports("mutants", "--within", "0")[0]
            if report["verdict"] == "WAITING":
                report = self.reports("mutants", "--faults", f"{report['left'][0]}:{report['left'][0] + 2}")[0]
            if report["verdict"] != "WAITING":
                break
        self.assertGreater(len(shares), 1)
        self.assertEqual(untimed(report), untimed(whole))
        self.assertEqual(list(self.results.glob("*.faults.part-*.json")), [])

    def test_a_spoiled_share_is_planted_again(self) -> None:
        self.reports("mutants", "--faults", "0:3")
        (path,) = self.results.glob("*.faults.part-0-3.json")
        given = json.loads(path.read_bytes())
        content = given["content"] | {"0": "survived"}
        for name, row in {"digest": given | {"content": content}, "answer": given | {"content": content, "digest": digest_of(content)}, "draw": given | {"of": []}}.items():
            self.put({path: json.dumps(row).encode()})
            with self.subTest(name=name):
                self.assertIn(0, self.reports("mutants", "--within", "0")[0]["left"])
        self.put({path: json.dumps(given).encode()})
        self.assertNotIn(0, self.reports("mutants", "--within", "0")[0]["left"])


if __name__ == "__main__":
    unittest.main()
