from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

MODES = ("simulated", "strict", "real")


def _choice() -> argparse.Namespace:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("names", nargs="*")
    for option in ("--map", "--tree", "--images", "--states", "--jobs", "--cases", "--within"):
        shared.add_argument(option)
    shared.add_argument("--mode", action="append")
    shared.add_argument("--json", action="store_true")
    parser = argparse.ArgumentParser()
    actions = parser.add_subparsers(dest="action", required=True)
    for action in ("check", "prove", "mutants", "record"):
        actions.add_parser(action, parents=[shared])
    return parser.parse_args()


def _answer(document: dict, is_sound: bool, script: dict) -> int:
    print(json.dumps({"schema": 1, **document}))
    return script.get("exit", 0 if is_sound else 1)


def _holds(rule: dict, tree: Path) -> bool:
    lists = [path.read_text() for path in sorted((tree / "rom/eur").glob("*.txt"))]
    is_hidden = "hidden" in rule and any(re.search(rule["hidden"], text) for text in lists)
    return re.search(rule["in"], (tree / rule["path"]).read_text()) is not None and not is_hidden


def _verdict(script: dict, tree: Path, name: str, mode: str, is_probe: bool) -> tuple[str, list[str]]:
    for rule in script.get("rules", []):
        if rule["name"] == name and not (is_probe and rule.get("late")) and _holds(rule, tree):
            return rule["verdict"], rule.get("reasons", [])
    return script.get("verdicts", {}).get(f"{name} {mode}", "equal"), []


def _check(script: dict, tree: Path) -> int:
    rows = [("RESULT", rule["name"], "too narrow", True) for rule in script.get("refusals", []) if _holds(rule, tree)]
    rows += script.get("remarks", [])
    remarks = [dict(zip(("kind", "name", "text", "refused"), row, strict=True)) for row in rows]
    stale = script.get("stale", [])
    return _answer({"remarks": remarks, "stale": stale}, not stale and not any(row["refused"] for row in remarks), script)


def main() -> int:
    choice = _choice()
    tree = Path(choice.tree)
    script = json.loads(Path(__file__).with_name("script.json").read_text())
    time.sleep(script.get("sleeps", {}).get(choice.action, 0))
    if choice.action == "check":
        return _check(script, tree)
    if choice.action == "record":
        return _answer({"written": [], "missing": script.get("missing", [])}, not script.get("missing"), script)
    reports = []
    for name in choice.names[: script.get("answers", len(choice.names))]:
        for mode in ["mutants"] if choice.action == "mutants" else choice.mode or MODES:
            verdict, reasons = _verdict(script, tree, name, mode, choice.cases is not None)
            reports.append({"name": name, "mode": mode, "verdict": verdict, "reasons": reasons})
    return _answer({"reports": reports}, all(row["verdict"] == "equal" for row in reports), script)


if __name__ == "__main__":
    sys.exit(main())
