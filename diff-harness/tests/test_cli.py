import contextlib
import io
import runpy
import shlex
import sys
import tempfile
import unittest
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from unittest import mock

from harness import cli
from harness.battle.campaign import BATTLES
from harness.benches import BENCHES, Shard
from harness.errors import Unavailable
from harness.report import Outcome, fault
from harness.rom import KNOWN_ROMS, identify
from harness.verdict import Verdict

RUN = Path(__file__).resolve().parents[1] / "run.py"


def quietly(action, *arguments):
    output, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        code = action(*arguments)
    return code, output.getvalue(), errors.getvalue()


def refused(*arguments):
    try:
        quietly(cli.main, arguments)
    except SystemExit as stop:
        return stop.code
    return None


class ArgumentTest(unittest.TestCase):
    def test_wrong_usage_exits_with_two(self):
        for arguments in (
            (), ("rom", "dance"), ("rom", "--case", "3"),
            ("rom", "rules", "battles", "--case", "3"),
            ("rom", "--jobs", "0"), ("rom", "--unknown"), ("rom", "rules", "--export", "there"),
            ("rom", "scenes", "--case", "duel", "--export", "there"),
        ):
            self.assertEqual(refused(*arguments), cli.UNAVAILABLE, arguments)

    def test_no_name_runs_every_bench_once(self):
        self.assertEqual(cli.parse(["rom"]).bench, list(BENCHES))
        self.assertEqual(cli.parse(["rom", "rules", "rules"]).bench, ["rules"])

    def test_the_help_names_each_silenced_function_and_exit_status(self):
        out = io.StringIO()
        with self.assertRaises(SystemExit) as stop, contextlib.redirect_stdout(out):
            cli.parse(["--help"])
        self.assertEqual(stop.exception.code, 0)
        shown = out.getvalue()
        for function in (*cli.silence.BATTLE, *cli.silence.FIELD):
            self.assertIn(f"{function.address:#010x}: {function.reason}", shown)
        self.assertIn("2  wrong usage, a case that does not exist or a missing prerequisite", shown)

    def test_a_replay_command_names_the_bench_the_case_and_the_core(self):
        options = cli.parse(["a.nds", "rules", "--core", "there"])
        command = cli.replay_command(options, "rules", "poison:3")
        self.assertEqual(
            command, "python3 diff-harness/run.py a.nds rules --case poison:3 --core there"
        )

    def test_a_replay_command_quotes_a_path_with_a_space(self):
        options = cli.parse(["my games/a.nds", "rules", "--core", "my core"])
        command = shlex.split(cli.replay_command(options, "rules", "poison:3"))
        self.assertEqual(cli.parse(command[2:]).rom, options.rom)
        self.assertEqual(cli.parse(command[2:]).core, options.core)

    def test_a_kind_of_cases_is_replayed_whole(self):
        for bench, kind in (("scouting", "ordinary"), ("scouting", "random"), ("formulas", "known")):
            replayed = list(BENCHES[bench].locate(kind))
            self.assertEqual(replayed, [one for one in BENCHES[bench].shards() if one.part == kind])

    def test_an_unknown_case_is_refused(self):
        for bench, case in (
            ("battles", ""), ("rules", ""), ("roster", ""), ("battles", "x"), ("battles", "²"),
            ("battles", str(BATTLES)), ("rules", "poison:²"),
            ("formulas", "skill:²"), ("rules", "dance:1"), ("formulas", "skill:99999999"),
            ("primitives", "dice:1"), ("scouting", "critical:9999"), ("roster", "nobody-1"),
        ):
            with self.assertRaises(Unavailable):
                list(BENCHES[bench].locate(case))


class ExportTest(unittest.TestCase):
    def exported(self, name, notes):
        bench = replace(BENCHES[name], shards=lambda: iter((Shard(name, "", range(0)),)))
        outcome = Outcome(Counter(), [fault("x", "turn", ValueError("x"))], notes)
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch.dict(BENCHES, {name: bench}),
            mock.patch.object(cli, "ProcessPoolExecutor", ThreadPoolExecutor),
            mock.patch.object(cli, "Workshop"),
            mock.patch.object(cli, "_play", return_value=(outcome, 0.0)),
        ):
            options = cli.parse(["a.nds", name, "--export", directory])
            verdicts, _, _ = quietly(cli._run_all, options, None)
            self.assertFalse(verdicts[name].conforms)
            (written,) = Path(directory).iterdir()
            return written.name, written.read_text(encoding="ascii")

    def test_the_records_come_from_the_game_even_when_the_core_diverges(self):
        self.assertEqual(self.exported("scenes", {"duel": ["a", "b"]}), (
            "observed.txt", "[duel]\na\nb\n"
        ))
        notes = {"gifts 1": ["c"], "gifts 0": ["b"], "bred 0": ["a"], "leftovers 0": ["d"]}
        self.assertEqual(self.exported("roster", notes), ("team_cases.txt", "a\nb\nc\nd\n"))


class RomTest(unittest.TestCase):
    def test_an_unknown_or_missing_rom_exits_with_two(self):
        with tempfile.TemporaryDirectory() as directory:
            other = Path(directory, "other.nds")
            other.write_bytes(b"not a rom")
            code, _, errors = quietly(cli.main, [str(other)])
            self.assertEqual(code, cli.UNAVAILABLE)
            self.assertIn("unknown rom, sha256=", errors)
            code, _, errors = quietly(cli.main, [str(Path(directory, "absent.nds"))])
            self.assertEqual(code, cli.UNAVAILABLE)
            self.assertIn("cannot read the rom", errors)

    def test_a_known_rom_gives_its_region(self):
        with tempfile.TemporaryDirectory() as directory:
            rom = Path(directory, "known.nds")
            rom.write_bytes(b"known")
            with mock.patch.dict(KNOWN_ROMS, {}, clear=True):
                with self.assertRaises(Unavailable) as refusal:
                    identify(rom)
                digest = str(refusal.exception).split("sha256=")[1]
                KNOWN_ROMS[digest] = "EUR"
                self.assertEqual(identify(rom).region, "EUR")


class VerdictTest(unittest.TestCase):
    def settle(self, *divergences):
        bench = BENCHES["primitives"]
        outcome = Outcome(Counter(bench.due), list(divergences))
        return quietly(cli._settle, bench, outcome, 1.0, cli.parse(["a.nds", bench.name]))

    def test_a_conforming_bench_shows_its_counts(self):
        verdict, output, _ = self.settle()
        self.assertTrue(verdict.conforms)
        self.assertTrue(output.startswith("primitives OK draws=16384 save_slots=24 "))

    def test_a_diverging_bench_shows_each_case_and_its_replay(self):
        many = [fault(f"poison:{n}", "turn", ValueError("x")) for n in range(7)]
        verdict, output, _ = self.settle(*many)
        self.assertFalse(verdict.conforms)
        self.assertIn("primitives DIVERGES", output)
        self.assertEqual(output.count("replay: python3"), cli.SHOWN_DIVERGENCES)
        self.assertIn("2 more cases diverge", output)

    def test_the_exit_status_follows_the_verdict(self):
        for verdict, status in (
            (Verdict.OK, cli.CONFORMS), (Verdict.KNOWN_GAP, cli.CONFORMS),
            (Verdict.INCOMPLETE, cli.DIVERGES), (Verdict.DIVERGES, cli.DIVERGES),
        ):
            with (
                mock.patch.object(cli, "identify"), mock.patch.object(cli, "prepare"),
                mock.patch.object(cli.Materials, "gather"),
                mock.patch.object(cli, "_run_all", return_value={"scouting": verdict}),
            ):
                self.assertEqual(quietly(cli.main, ["a.nds"])[0], status)

    def test_a_missing_core_exits_with_two(self):
        with (
            mock.patch.object(cli, "identify"),
            mock.patch.object(cli, "prepare", side_effect=Unavailable("no cargo")),
        ):
            code, _, errors = quietly(cli.main, ["a.nds"])
        self.assertEqual((code, errors), (cli.UNAVAILABLE, "error: no cargo\n"))

    def test_a_missing_dependency_exits_with_two(self):
        kept = {name: None for name in ("unicorn", "unicorn.arm_const")}
        gone = [name for name in sys.modules if name.split(".")[0] == "harness"]
        with mock.patch.dict(sys.modules, kept):
            for name in gone:
                del sys.modules[name]
            start = runpy.run_path(str(RUN))["start"]
            code, _, errors = quietly(start)
        self.assertEqual(code, 2)
        self.assertIn("pip install --require-hashes", errors)
