from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from bench.files import as_json, write_whole
from bench.judge import DIVERGES, EQUAL, PROTOTYPE, SIMULATED, STRICT
from bench.keys import key_of
from bench.workbench import Bench

MUTANTS, REFUTED, FAULTS, TRIES = "mutants", "refuted", "faults", "tries"

type Row = dict[str, Any]


def _without_map(plan: Row) -> Row:
    return {name: value for name, value in plan.items() if name != "map"}


class Results:
    def __init__(self, bench: Bench) -> None:
        self.bench = bench
        self.folder = bench.program.tree.workshop / "results"

    def _path(self, name: str, kind: str) -> Path:
        module, address = self.bench.symbols.by_name[name].place
        return self.folder / module / f"{address:#010x}.{kind}.json"

    def _extra(self, name: str, mode: str) -> list:
        if mode == MUTANTS:
            return [sorted(self.bench.bounds.mutants.get(name, ())), self._extra(name, STRICT)]
        unswept = self.bench.bounds.unswept.get(name, set())
        ours = sorted([*line] for line in self.bench.bounds.ours.get(name, set()) | unswept)
        if mode == STRICT:
            return [*sorted([cell, site] for cell, site in self.bench.bounds.strict.get(name, ())), *ours]
        return ours if mode == SIMULATED else sorted([*line] for line in unswept)

    def key(self, name: str, touched: list[str]) -> str:
        return key_of(self.bench, name, touched)

    def _key(self, name: str, mode: str, touched: list[str]) -> str:
        return self.key(name, self.bench.bounds.reaching_all() if mode == MUTANTS else touched)

    def _row(self, name: str, kind: str) -> Row:
        try:
            row = json.loads(self._path(name, kind).read_bytes())
        except (OSError, ValueError):
            return {}
        return row if isinstance(row, dict) else {}

    def keep(self, name: str, mode: str, plan: Row, report: Row) -> Row:
        place, extra = self._path(name, mode), self._extra(name, mode)
        refuted = self.refuted(name, mode)
        if report["verdict"] == EQUAL and refuted is not None and _without_map(refuted["plan"]) != _without_map(plan):
            told = json.dumps(refuted["plan"], sort_keys=True)
            reasons = [f"{refuted['reason']}, seen before for the same code", f"it is forgotten when this plan passes: {told}"]
            return report | {"verdict": DIVERGES, "reasons": reasons}
        if report["verdict"] == EQUAL:
            self._path(name, f"{mode}.{REFUTED}").unlink(missing_ok=True)
            row = {"key": self._key(name, mode, report["touched"]), "plan": plan, "extra": extra, "report": report}
            write_whole(place, as_json(row))
            self._path(name, f"{mode}.{TRIES}").unlink(missing_ok=True)
            return report
        if report["verdict"] == DIVERGES:
            row = {"key": self._key(name, mode, []), "plan": plan, "extra": extra, "reason": report["reasons"][0]}
            write_whole(self._path(name, f"{mode}.{REFUTED}"), as_json(row))
        if report["verdict"] == PROTOTYPE:
            self._path(name, SIMULATED).unlink(missing_ok=True)
        if report["verdict"] == DIVERGES or self._row(name, mode).get("plan") == plan:
            place.unlink(missing_ok=True)
        return report

    def tries(self, name: str, mode: str) -> int:
        count = self._row(name, f"{mode}.{TRIES}").get("tries")
        return count if isinstance(count, int) else 0

    def note_try(self, name: str, mode: str) -> None:
        write_whole(self._path(name, f"{mode}.{TRIES}"), as_json({"tries": self.tries(name, mode) + 1}))

    def refuted(self, name: str, mode: str) -> Row | None:
        row = self._row(name, f"{mode}.{REFUTED}")
        is_same = row.get("key") == self._key(name, mode, []) and row.get("extra") == self._extra(name, mode)
        return row if is_same and "plan" in row and "reason" in row else None

    def _unusual(self, name: str) -> set[str]:
        function = self.bench.game.function(self.bench.symbols.by_name[name].place)
        return set() if function is None else set(function.flow.unusual) - self.bench.bounds.unset.get(name, set())

    def cleared(self, name: str) -> int:
        report = self._passing(name, SIMULATED) if name in self.bench.program.units else None
        return 0 if report is None else report["cases"]

    def held(self, name: str, mode: str, plan: Row) -> Row | None:
        report = self._passing(name, mode)
        return report | {"name": name} if report is not None and self._row(name, mode).get("plan") == plan else None

    def _passing(self, name: str, mode: str) -> Row | None:
        row = self._row(name, mode)
        report = row.get("report")
        if not isinstance(report, dict) or report.get("verdict") != EQUAL or self.refuted(name, mode) is not None:
            return None
        if row.get("key") != self._key(name, mode, report.get("touched", [])) or row.get("extra") != self._extra(name, mode):
            return None
        if mode in (SIMULATED, STRICT) and not self._unusual(name) <= set(report.get("unread", ())):
            return None
        return report

    def touched(self, name: str, mode: str) -> list[str]:
        return self._row(name, mode).get("report", {}).get("touched", [])

    def _of(self, name: str, drawn: str) -> list:
        return [self._key(name, MUTANTS, []), self._extra(name, STRICT), drawn]

    def answers(self, name: str, drawn: str) -> dict[int, str]:
        row = self._row(name, FAULTS)
        if row.get("of") != self._of(name, drawn) or not isinstance(row.get("answers"), dict):
            return {}
        return {int(rank): str(answer) for rank, answer in row["answers"].items() if rank.isdecimal()}

    def keep_answers(self, name: str, drawn: str, answers: dict[int, str]) -> None:
        write_whole(self._path(name, FAULTS), as_json({"of": self._of(name, drawn), "answers": answers}))
