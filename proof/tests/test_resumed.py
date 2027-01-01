from __future__ import annotations

import json
import subprocess
import time
import unittest
from collections.abc import Callable, Iterable, Iterator
from unittest.mock import patch

from tests import test_systematic
from tests.needs import bench_only

try:
    from bench import mutants, tree, workers
    from bench.chosen import Planted
    from bench.errors import Unrun
    from bench.joint import TOGETHER
    from bench.pieces import is_an_answer
    from tests.test_planted import faster, untimed
    from tests.test_severed import body
    from tests.test_systematic import FILLED, HELD
except ModuleNotFoundError:
    mutants, FILLED = None, ""

STEPS = 1
TWICE = ("\tq->kind = p->b / 10;\n", "\tu16 k = p->b / 10;\n\tu16 n = k;\n\n\tq->kind = n;\n")


def slowly(work: Callable, task: Planted, pipe: object) -> None:
    time.sleep(0.02 * (task.rank % 4))
    workers_serve(work, task, pipe)


workers_serve = workers._serve if mutants else None


class Cut:
    def __init__(self, most: int) -> None:
        self.most, self.left, self.played, self.each_apart = most, most, [], workers.each_apart

    def __call__(self, work: Callable, tasks: Iterable[Planted], jobs: int, seconds: float) -> Iterator[tuple[Planted, str | None, str]]:
        for task, answer, cause in self.each_apart(work, tasks, jobs, seconds):
            is_step = task.rank >= TOGETHER
            if is_step and not self.left:
                yield task, None, workers.STOPPED
                continue
            self.left -= is_step
            self.played.append(task.rank)
            yield task, answer, cause


@bench_only
class Resumed(unittest.TestCase):
    def setUp(self) -> None:
        self.survivors = test_systematic.Survivors()
        self.survivors.setUp()
        self.addCleanup(self.survivors.doCleanups)
        self.results = self.survivors.commands.sample.tree / "build/proof/results/arm9"
        right, wrong = (FILLED % "u32" + body(HELD), FILLED.replace(*TWICE) % "u16" + body(HELD))
        self.cut = Cut(1 << 30)
        with patch.object(mutants, "each_apart", self.cut):
            self.whole = untimed(self.survivors.planted(right, wrong))
        self.assertTrue(any("u16 becomes unsigned int" in each for each in self.whole["reasons"]), self.whole["reasons"])

    def report(self, *arguments: str) -> dict:
        return untimed(json.loads(self.survivors.commands.run_main("mutants", "f", "--json", *arguments)[1])["reports"][0])

    def forget(self) -> None:
        for path in self.results.glob("*"):
            path.unlink()

    def test_a_slow_machine_gives_the_same_line(self) -> None:
        self.forget()
        with patch("time.monotonic", faster(1_000_000, is_everywhere=False)), patch.object(workers, "_serve", slowly):
            self.assertEqual(self.report(), self.whole)

    def test_a_campaign_cut_among_the_widths_goes_on(self) -> None:
        for arguments in ((), ("--faults", "0:9999")):
            self.forget()
            played: list[int] = []
            halts = 0
            for _ in range(100):
                cut = Cut(STEPS)
                with patch.object(mutants, "each_apart", cut):
                    report = self.report(*arguments)
                played += cut.played
                if report["verdict"] != mutants.WAITING:
                    break
                halts += 1
                self.assertEqual((report["halted"], report["left"]), ("clock", ["widths"]))
            with self.subTest(arguments=arguments):
                self.assertGreater(halts, 2)
                self.assertEqual(report, self.whole)
                self.assertEqual(sorted(played), sorted(self.cut.played))

    def test_ranks_planted_apart_leave_the_widths_to_the_last_turn(self) -> None:
        self.forget()
        for _ in range(50):
            report = self.report("--within", "0")
            if report.get("left", ["widths"]) == ["widths"]:
                break
            first = report["left"][0]
            self.report("--faults", f"{first}:{first + 4}")
        self.assertEqual(self.report(), self.whole)

    def test_the_work_of_the_widths_is_counted(self) -> None:
        def free(work: Callable, tasks: Iterable[Planted], jobs: int, seconds: float) -> Iterator[tuple[Planted, str | None, str]]:
            for task, answer, cause in workers.each_apart(work, tasks, jobs, seconds):
                yield task, mutants.parted(answer)[0] if answer is not None and task.rank >= TOGETHER else answer, cause

        self.forget()
        with patch.object(mutants, "each_apart", free):
            report = self.report()
        self.assertEqual(report["reasons"], self.whole["reasons"])
        self.assertLess(report["work"], self.whole["work"])
        self.assertLess(report["cases"], self.whole["cases"])

    def test_a_machine_without_room_refuses_no_fault(self) -> None:
        launch = tree._launch
        for cause in (
            "game/ours.c:1:1: fatal error: error writing to /tmp/ccBKfmQA.s: No space left on device\ncompilation terminated.\n",
            "virtual memory exhausted: Cannot allocate memory\n",
        ):
            self.forget()
            asked: list[list[str]] = []

            def short(command: list[str], folder: object, cause: str = cause, asked: list[list[str]] = asked) -> subprocess.CompletedProcess[str]:
                asked.append(command)
                return subprocess.CompletedProcess(command, 1, "", cause) if len(asked) > 1 and "-MD" in command else launch(command, folder)

            with self.subTest(cause=cause), patch.object(tree, "_launch", short):
                report = self.report()
                self.assertEqual((report["verdict"], report["halted"]), ("WAITING", "signal"))
        self.assertEqual(self.report(), self.whole)

    def test_a_compiler_that_is_stopped_refuses_no_fault(self) -> None:
        self.forget()
        launch, asked = tree._launch, []

        def stopped(command: list[str], folder: object) -> subprocess.CompletedProcess[str]:
            asked.append(command)
            if len(asked) > 1 and "-MD" in command:
                raise Unrun("stopped")
            return launch(command, folder)

        with patch.object(tree, "_launch", stopped):
            report = self.report()
        self.assertEqual((report["verdict"], report["halted"]), ("WAITING", "signal"))
        self.assertEqual(self.report(), self.whole)


@bench_only
class Launched(unittest.TestCase):
    def test_a_compiler_killed_or_out_of_time_is_no_refusal(self) -> None:
        folder = tree.WORKSHOP.parent.parent
        for command in (["sh", "-c", "kill -9 $$"], ["sh", "-c", "echo 'gcc: fatal error: Killed signal terminated program cc1' >&2; exit 1"], ["sleep", "5"]):
            with self.subTest(command=command), patch.object(tree, "SECONDS", 0.2), self.assertRaises(Unrun):
                tree._launch(command, folder)
        self.assertEqual(tree._launch(["sh", "-c", "exit 1"], folder).returncode, 1)


@bench_only
class Kept(unittest.TestCase):
    def test_an_answer_that_no_step_gives_is_told(self) -> None:
        step = str(TOGETHER + 4)
        for answer in ("survived", "open", "kept 0123456789abcdef 1 12", "[]", '[["a.c", 3, "cut"]]', "survived|3|400", "refused|1|2"):
            self.assertTrue(is_an_answer(step, answer), answer)
        for answer in ("kept 01", "[3]", '[["a.c", "3", "cut"]]', "refused [false]", 'refused [false, {"registers": [1]}]', "nothing", 3):
            self.assertFalse(is_an_answer(step, answer), answer)
        for answer in ("survived", "[]", "refused [false, {}]"):
            self.assertFalse(is_an_answer("3", answer), answer)


if __name__ == "__main__":
    unittest.main()
