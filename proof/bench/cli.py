from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from bench.checks import remarks_on
from bench.errors import Misused, Refused
from bench.gamemap import MODULES
from bench.session import REPOSITORY, Session

PASSED, FAILED, MISUSED = 0, 1, 2


def _shared() -> argparse.ArgumentParser:
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("--map", type=Path, default=REPOSITORY / "map", help="folder of the map")
    shared.add_argument("--json", action="store_true", help="one JSON document on the standard output")
    return shared


def _for_functions(shared: argparse.ArgumentParser) -> argparse.ArgumentParser:
    chosen = argparse.ArgumentParser(add_help=False, parents=[shared])
    chosen.add_argument("names", nargs="*", metavar="function", help="functions, all those written in C by default")
    chosen.add_argument("--tree", type=Path, default=Path(), help="tree of the game in C, the current folder by default")
    chosen.add_argument("--cc", default="arm-none-eabi-gcc", help="compiler of the game")
    chosen.add_argument("--module", choices=MODULES, help="functions of one module only")
    return chosen


def parser() -> argparse.ArgumentParser:
    shared = _shared()
    chosen = _for_functions(shared)
    whole = argparse.ArgumentParser(prog="python3 proof/run.py", description="Compare the game in C with its original code.")
    actions = whole.add_subparsers(dest="action", required=True, metavar="action")
    actions.add_parser("check", parents=[chosen], help="compare the prototypes with the map, without running anything")
    return whole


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
