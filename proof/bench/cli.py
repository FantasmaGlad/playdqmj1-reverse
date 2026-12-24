from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from bench.checks import remarks_on
from bench.errors import Misused, Refused
from bench.gamemap import MODULES
from bench.judge import EQUAL, MODES
from bench.prove import Prover
from bench.session import REPOSITORY, Session, path_from

PASSED, FAILED, MISUSED = 0, 1, 2
MOST_JOBS = 16


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("a number above zero is expected")
    return value


def _jobs(text: str) -> int:
    value = _positive(text)
    if value > MOST_JOBS:
        raise argparse.ArgumentTypeError(f"{MOST_JOBS} processes at most")
    return value


def _shared() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--map", type=Path, default=REPOSITORY / "map", help="folder of the map")
    shared.add_argument("--rom", type=Path, default=path_from("PLAYDQMJ1_ROM_EUR"), help="European rom, or PLAYDQMJ1_ROM_EUR")
    shared.add_argument("--images", type=Path, default=path_from("PLAYDQMJ1_IMAGES"), help="modules written by dqmj1-map images")
    shared.add_argument("--states", type=Path, default=path_from("PLAYDQMJ1_STATES"), help="folder of states, or PLAYDQMJ1_STATES")
    shared.add_argument("--state", help="name of the state to start from, the first that has loaded the module by default")
    shared.add_argument("--jobs", type=_jobs, default=3, help="processes at once, 3 by default")
    shared.add_argument("--json", action="store_true", help="one JSON document on the standard output")
    return shared


def _for_functions(shared: argparse.ArgumentParser) -> argparse.ArgumentParser:
    chosen = argparse.ArgumentParser(add_help=False, parents=[shared])
    chosen.add_argument("names", nargs="*", metavar="function", help="functions, all those written in C by default")
    chosen.add_argument("--tree", type=Path, default=Path(), help="tree of the game in C, the current folder by default")
    chosen.add_argument("--cc", default="arm-none-eabi-gcc", help="compiler of the game")
    chosen.add_argument("--module", choices=MODULES, help="functions of one module only")
    return chosen


def _add_budget(parser: argparse.ArgumentParser, modes: Sequence[str]) -> None:
    parser.add_argument("--mode", action="append", choices=MODES, help=f"{', '.join(modes)} by default, repeat for several")
    parser.add_argument("--cases", type=_positive, help="valid cases per seed")
    parser.add_argument("--seconds", type=float, help="most seconds per seed, a function cut short is never equal")
    parser.add_argument("--seed", type=_positive, help="first seed")
    parser.add_argument("--stop-at", action="append", default=[], metavar="function", help="with real callees, simulate this one")


def parser() -> argparse.ArgumentParser:
    shared = _shared()
    chosen = _for_functions(shared)
    whole = argparse.ArgumentParser(prog="python3 proof/run.py", description="Compare the game in C with its original code.")
    actions = whole.add_subparsers(dest="action", required=True, metavar="action")
    prove = actions.add_parser("prove", parents=[chosen], help="run both and compare")
    _add_budget(prove, MODES)
    prove.add_argument("--fresh", action="store_true", help="prove again what is already proved")
    prove.add_argument("--within", type=float, default=240.0, help="seconds after which the command stops, 240 by default")
    actions.add_parser("check", parents=[chosen], help="compare the prototypes with the map, without running anything")
    return whole


def _line(report: dict[str, Any]) -> str:
    head = f"{report['name']:28} {report['mode']:9} {report['verdict']:9}"
    extra = " ".join(f"{name}={count}" for name, count in report["counts"].items())
    told = f"{report['cases']} cases {report['reached']}/{report['outcomes']} outcomes cuts {report['cuts']} carries {report['carries']} {report['seconds']}s {extra}"
    held = " (held)" if report.get("held") else ""
    return "\n".join([f"{head} {told}{held}", *(f"    {reason}" for reason in report["reasons"])])


def _reported(reports: Iterable[dict[str, Any]], as_document: bool) -> int:
    tally: Counter[str] = Counter()
    kept = []
    for report in reports:
        tally[report["verdict"]] += 1
        kept.append(report)
        if not as_document:
            print(_line(report), flush=True)
    kept.sort(key=lambda report: (report["module"], report["address"], report["mode"]))
    if as_document:
        print(json.dumps({"schema": 1, "tally": dict(sorted(tally.items())), "reports": kept}, indent=2))
    else:
        print(f"total: {', '.join(f'{count} {verdict}' for verdict, count in sorted(tally.items()))}")
    return PASSED if kept and set(tally) == {EQUAL} else FAILED


def _check(session: Session) -> int:
    remarks = list(remarks_on(session.bench, session.names))
    refused = sum(remark.is_refusal for remark in remarks)
    if session.choice.json:
        rows = [{"kind": each.kind, "name": each.name, "text": each.text, "refused": each.is_refusal} for each in remarks]
        print(json.dumps({"schema": 1, "functions": len(session.names), "remarks": rows}, indent=2))
    else:
        for remark in remarks:
            print(f"{'error' if remark.is_refusal else 'note'}: {remark}")
        print(f"{len(session.names)} functions, {refused} refusals")
    return FAILED if refused else PASSED


def _act(choice: argparse.Namespace) -> int:
    session = Session(choice)
    if choice.action == "prove":
        choice.mode = choice.mode or list(MODES)
        return _reported(Prover(session).run(), choice.json)
    return _check(session)


def main(arguments: Sequence[str] | None = None) -> int:
    choice = parser().parse_args(arguments)
    try:
        return _act(choice)
    except Misused as error:
        print(f"error: {error}", file=sys.stderr)
        return MISUSED
    except Refused as error:
        print(f"error: {error}", file=sys.stderr)
        return FAILED
