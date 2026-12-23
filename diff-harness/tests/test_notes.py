import json
import shlex
import unittest
from pathlib import Path

from harness import cli
from harness.benches import BENCHES

MAP = Path(__file__).resolve().parents[2] / "map"


def named_by_the_notes():
    for path in sorted(MAP.glob("*/notes.json")):
        for note in json.loads(path.read_text(encoding="utf-8"))["entries"]:
            if "bench" in note:
                yield note["id"], note["bench"]


class NotesTest(unittest.TestCase):
    def test_every_bench_and_case_that_a_note_names_exist(self):
        named = list(named_by_the_notes())
        self.assertGreaterEqual(len(named), 70)
        for identifier, bench in named:
            with self.subTest(note=identifier, bench=bench):
                options = cli.parse(["eur.nds", *shlex.split(bench)])
                if options.case is None:
                    continue
                self.assertTrue(list(BENCHES[options.bench[0]].locate(options.case)))
                if options.bench == ["roster"]:
                    self.assertRegex(options.case, r"-\d+$")


if __name__ == "__main__":
    unittest.main()
