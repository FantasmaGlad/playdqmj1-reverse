from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from batching.errors import Misused, Refused, Rejected
from batching.files import as_json, digest_of, read_bytes
from batching.launch import launch

REPOSITORY = Path(__file__).resolve().parents[2]
SIMULATED, STRICT, REAL, MUTANTS = "simulated", "strict", "real", "mutants"
MODES = (SIMULATED, STRICT, REAL)
EQUAL, WAITING = "equal", "WAITING"
VERDICTS = frozenset((EQUAL, "SHORT", "PARTIAL", "DIVERGES", "CRASHED", "PROTOTYPE", "unstable", WAITING))
PASSED, FAILED = 0, 1
REJECTION = "error: "
MARGIN, MOST_MARGIN = 0.25, 30.0
LARGEST_PROGRAM = 4 << 20


@dataclass(frozen=True)
class Verdict:
    name: str
    mode: str
    word: str
    reasons: tuple[str, ...]

    @property
    def is_equal(self) -> bool:
        return self.word == EQUAL

    @property
    def is_waiting(self) -> bool:
        return self.word == WAITING

    def __str__(self) -> str:
        why = f": {self.reasons[0]}" if self.reasons else ""
        return f"{self.name} {self.mode} {self.word}{why}"


@dataclass(frozen=True)
class Checked:
    refusals: dict[str, tuple[str, ...]]
    stale: dict[str, str]


class Prover:
    def __init__(self, program: Path, game_map: Path, images: Path | None, states: Path | None, jobs: int) -> None:
        if not program.is_file():
            raise Misused(f"{program} is missing, name the bench with --bench")
        self.program, self.map, self.images, self.states, self.jobs = program, game_map, images, states, jobs

    def fingerprint(self) -> str:
        folder = self.program.parent
        files = {str(path.relative_to(folder)): digest_of(read_bytes(path, LARGEST_PROGRAM)) for path in sorted(folder.rglob("*.py"))}
        return digest_of(as_json(files).encode())

    def _ask(self, action: str, tree: Path, names: Sequence[str], options: Sequence[str], seconds: float) -> tuple[int, dict]:
        command = [sys.executable, "-B", str(self.program), action, "--json", "--map", str(self.map), "--tree", str(tree)]
        for option, value in (("--images", self.images), ("--states", self.states)):
            command += [option, str(value)] if value is not None else []
        made = launch([*command, "--jobs", str(self.jobs), *options, "--", *names], seconds=seconds)
        if made.code not in (PASSED, FAILED):
            raise Refused(self.program, 0, f"{action} gives exit status {made.code}: {made.errors.strip()[-2000:]}")
        try:
            document = json.loads(made.output)
        except ValueError as error:
            kind = Rejected if made.errors.strip().split("\n")[-1].startswith(REJECTION) else Refused
            raise kind(self.program, 0, f"{action} fails: {made.errors.strip()[-2000:] or 'no document'}") from error
        if not isinstance(document, dict) or document.get("schema") != 1:
            raise Refused(self.program, 0, f"{action} writes another schema")
        return made.code, document

    def check(self, tree: Path) -> Checked:
        code, told = self._ask("check", tree, (), (), 120.0)
        refusals: dict[str, tuple[str, ...]] = {}
        stale = {}
        try:
            for row in told["remarks"]:
                if row["refused"]:
                    refusals[row["name"]] = (*refusals.get(row["name"], ()), f"{row['kind']} {row['text']}")
            for row in told["stale"]:
                name, _, why = row.partition(": ")
                stale[name] = why
        except (AttributeError, KeyError, TypeError) as error:
            raise Refused(self.program, 0, f"check writes something else than remarks: {error!r}") from error
        if (code == PASSED) != (not refusals and not stale):
            raise Refused(self.program, 0, f"check gives exit status {code} against its own remarks")
        return Checked(refusals, stale)

    def prove(
        self, tree: Path, names: Sequence[str], within: float, modes: Sequence[str] = MODES, cases: int | None = None
    ) -> list[Verdict]:
        options = [part for mode in modes for part in ("--mode", mode)]
        options += ["--cases", str(cases)] if cases is not None else []
        return self._judged("prove", tree, names, modes, options, within)

    def mutants(self, tree: Path, names: Sequence[str], within: float) -> list[Verdict]:
        return self._judged("mutants", tree, names, (MUTANTS,), (), within)

    def _judged(
        self, action: str, tree: Path, names: Sequence[str], modes: Sequence[str], options: Sequence[str], within: float
    ) -> list[Verdict]:
        if not names:
            return []
        inside = within - min(MOST_MARGIN, within * MARGIN)
        code, told = self._ask(action, tree, names, [*options, "--within", f"{inside:.1f}"], within)
        found: dict[tuple[str, str], Verdict] = {}
        try:
            for row in told["reports"]:
                found[row["name"], row["mode"]] = self._verdict(row)
        except (KeyError, TypeError) as error:
            raise Refused(self.program, 0, f"{action} writes something else than reports: {error!r}") from error
        wanted = {(name, mode) for name in names for mode in modes}
        if found.keys() != wanted:
            missing = sorted(wanted ^ found.keys())
            raise Refused(self.program, 0, f"{action} answers beside the question for {' '.join(missing[0])}")
        if (code == PASSED) != all(each.is_equal for each in found.values()):
            raise Refused(self.program, 0, f"{action} gives exit status {code} against its own verdicts")
        return [found[key] for key in sorted(found)]

    def _verdict(self, row: dict[str, Any]) -> Verdict:
        if row["verdict"] not in VERDICTS:
            raise Refused(self.program, 0, f"{row['name']}: unknown verdict {row['verdict']!r}")
        return Verdict(row["name"], row["mode"], row["verdict"], tuple(str(each) for each in row["reasons"]))

    def record(self, tree: Path, names: Sequence[str]) -> list[str]:
        code, told = self._ask("record", tree, names, (), 120.0)
        missing = told.get("missing")
        if not isinstance(missing, list) or (code == PASSED) != (not missing):
            raise Refused(self.program, 0, f"record gives exit status {code} against its own list")
        return [str(each) for each in missing]


def path_from(variable: str) -> Path | None:
    given = os.environ.get(variable)
    return Path(given) if given else None
