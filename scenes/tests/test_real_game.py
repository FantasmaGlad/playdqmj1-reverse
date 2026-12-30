import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from player import cli
from tests.test_documents import LIBRARY

RELAY = Path(__file__).with_name("relay.py")
ROM, BUILT = cli.ROM, "PLAYDQMJ1_SCENE_BUILT"
NEEDED = (cli.DRIVER, cli.STARTS, BUILT)
BATTLE = LIBRARY / "battle-first-turns.json"


@unittest.skipUnless(os.environ.get(ROM), f"{ROM} is not set: the real game is not played")
class RealGameTest(unittest.TestCase):
    def setUp(self):
        absent = [name for name in NEEDED if not os.environ.get(name)]
        self.assertEqual(absent, [], f"{ROM} is set, these variables have to be too")
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.directory = Path(holder.name)

    def run_cli(self, *arguments):
        out, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(errors):
            code = cli.main([str(one) for one in (*arguments, "--json")])
        return code, json.loads(out.getvalue() or "{}"), errors.getvalue()

    def compare(self, scene):
        return self.run_cli("compare", scene, "--built", os.environ[BUILT])

    def relayed(self, kind):
        program = self.directory / kind
        marker = self.directory / f"{kind}.second"
        words = sys.executable, "-I", RELAY, os.environ[cli.DRIVER], kind, 31, marker
        program.write_text("#!/bin/sh\nexec " + " ".join(f"'{word}'" for word in words) + "\n")
        program.chmod(0o755)
        with mock.patch.dict(os.environ, {cli.DRIVER: str(program)}):
            return self.compare(BATTLE)

    def test_every_scene_is_equal_and_reaches_what_it_says(self):
        for path in sorted(LIBRARY.glob("*.json")):
            with self.subTest(path.stem):
                code, told, errors = self.compare(path)
                self.assertEqual((code, told.get("verdict"), errors), (0, "equal", ""))
                self.assertGreater(told["pace"]["original"]["turns"], 0)

    def test_two_passages_of_the_original_are_identical(self):
        code, told, _ = self.run_cli("repeat", BATTLE)
        self.assertEqual((code, told["verdict"], told["equal"]), (0, "equal", told["checkpoints"]))

    def test_planted_faults_are_seen(self):
        for kind, found in (("picture", "picture"), ("memory", "main memory")):
            code, told, _ = self.relayed(kind)
            first = told["divergences"][0]
            self.assertEqual((code, first["checkpoint"]), (1, 30))
            self.assertEqual([one["what"] for one in first["findings"]], [found])

    def test_a_picture_lost_more_is_seen(self):
        code, told, _ = self.relayed("lost")
        self.assertEqual((code, told["verdict"], told["divergences"]), (1, "SLOWER", []))
        self.assertGreater(told["behind"]["frame"], 0)

    def test_silent_counters_and_a_fallen_emulator_are_seen(self):
        code, told, _ = self.relayed("mute")
        self.assertEqual((code, told["verdict"], told["divergences"]), (1, "MUTE", []))
        code, told, errors = self.relayed("crash")
        self.assertEqual((code, told), (1, {}))
        self.assertIn("the emulator left", errors)
