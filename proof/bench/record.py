from __future__ import annotations

from typing import Any

from bench.checks import remarks_on, used_by
from bench.errors import Refused
from bench.files import as_json, read_json, write_whole
from bench.gamemap import MODULES
from bench.judge import EQUAL, PLANS, PROTOTYPE, REAL, SIMULATED, STRICT
from bench.keys import RULES
from bench.plans import FAULTS_JUDGED, FAULTS_SEED, faults_row, row_of
from bench.results import MUTANTS, Results
from bench.session import Session

LARGEST_PROOF = 32 << 20
SCHEMA = 2
NEEDED = (SIMULATED, STRICT, REAL, MUTANTS)


def _measured(report: dict[str, Any]) -> dict[str, int]:
    return {"cases": report["cases"], "reached": report["reached"], "outcomes": report["outcomes"]}


class Recorder:
    def __init__(self, session: Session) -> None:
        self.session, self.bench = session, session.bench
        self.results = Results(self.bench)
        self.missing: list[str] = []
        self.is_older = False
        self.fingerprints: dict[str, dict[str, str]] = {}

    def _before(self, module: str) -> dict[str, dict[str, Any]]:
        path, self.is_older = self.session.tree.root / "proof" / f"{module}.json", False
        if not path.exists():
            return {}
        given = read_json(path, LARGEST_PROOF)
        try:
            self.is_older = given["schema"] != SCHEMA
            return {entry["address"]: entry for entry in given["entries"]}
        except (KeyError, TypeError) as error:
            raise Refused(path, 0, f"not the evidence of a module: {error!r}") from error

    def _entry(self, name: str, blamed: set[str], before: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
        held = {mode: self.results.held(name, mode, self._plan(name, mode)) for mode in NEEDED}
        lacking = [mode for mode, report in held.items() if report is None]
        if lacking:
            self.missing.append(f"{name}: no passing result of the whole plan for {', '.join(lacking)}")
            return None
        simulated, real, mutants = held[SIMULATED], held[REAL], held[MUTANTS]
        touched = sorted({row for report in held.values() for row in report["touched"]})
        is_blamed = bool(blamed & used_by(self.bench, [name]).keys())
        if is_blamed:
            self.missing.append(f"{name}: a prototype is refused, see check")
        address, printed = simulated["address"], self.fingerprints.get(name)
        if printed is None:
            self.missing.append(f"{name}: make fingerprints does not print it")
            return None
        old = before.get(address, {})
        is_same = old.get("object") == printed["object"]
        function = self.bench.game.function(self.bench.symbols.by_name[name].place)
        cells = function.reads | function.writes if function is not None else frozenset()
        bounds = self.bench.bounds.touching(name, cells, touched)
        return {
            "address": address,
            "name": name,
            "key": self.results.key(name, touched),
            "rules": RULES,
            "verdict": PROTOTYPE if is_blamed else EQUAL,
            "simulated": _measured(simulated),
            "real": _measured(real),
            "infeasible": simulated["infeasible"],
            "undefined": len(simulated["undefined"]),
            "endless": len(simulated["endless"]),
            "bounds": sum(row.startswith("domain") for row in bounds) + self._narrowed(name),
            "mutants": {each: mutants[each] for each in ("planted", "refused", "equivalent", "justified", "sites")},
            "object": printed["object"],
            "interface": printed["interface"],
            "reviewed": old.get("reviewed") if is_same else None,
            "scenes": old.get("scenes", []) if is_same else [],
        }

    def _plan(self, name: str, mode: str) -> dict[str, Any]:
        if mode == MUTANTS:
            return faults_row(self.session, name, FAULTS_JUDGED, FAULTS_SEED)
        return row_of(self.session, name, PLANS[mode])

    def _narrowed(self, name: str) -> int:
        used, bounds = used_by(self.bench, [name]), self.bench.bounds
        own = sum(parameter in bounds.parameters for parameter in used[name].names)
        return own + sum(each in bounds.results for each in used) + sum(function in used for function, _ in bounds.buffers)

    def stale(self) -> list[str]:
        found = []
        for module in MODULES:
            names = {self.bench.symbols.by_name[name].address: name for name in self.bench.program.functions(module)}
            for address, entry in self._before(module).items():
                name = names.get(int(address, 16))
                if name is None:
                    found.append(f"{module} {address}: no longer written in C")
                elif name in self.session.names and entry.get("key") != self.results.key(name, self._touched(name)):
                    found.append(f"{name}: its evidence is of another key, prove it again")
        return found

    def _touched(self, name: str) -> list[str]:
        return sorted({row for mode in NEEDED for row in self.results.touched(name, mode)})

    def run(self) -> list[str]:
        blamed = {remark.name for remark in remarks_on(self.bench, self.session.names) if remark.is_refusal}
        self.fingerprints = self.session.tree.fingerprints()
        written = []
        for module in MODULES:
            names = [name for name in self.session.names if self.bench.symbols.by_name[name].module == module]
            if not names:
                continue
            before = self._before(module)
            entries = [entry for name in names if (entry := self._entry(name, blamed, before)) is not None]
            fresh = {entry["address"] for entry in entries}
            alive = {f"{self.bench.symbols.by_name[name].address:#010x}" for name in self.bench.program.functions(module)}
            asked = {f"{self.bench.symbols.by_name[name].address:#010x}" for name in names}
            kept = [entry for address, entry in before.items() if address in alive - asked and address not in fresh]
            if self.is_older:
                self.missing += [f"{entry['name']}: its evidence is of another schema, record it again" for entry in kept]
            entries += [] if self.is_older else kept
            entries.sort(key=lambda entry: entry["address"])
            path = self.session.tree.root / "proof" / f"{module}.json"
            write_whole(path, as_json({"schema": SCHEMA, "module": module, "entries": entries}))
            written.append(f"{path.relative_to(self.session.tree.root)}: {len(entries)} functions")
        return written
