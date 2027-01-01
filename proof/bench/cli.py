from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from bench.callees import remarks_of_rows
from bench.checks import remarks_on
from bench.errors import Misused, Refused, Unrun
from bench.files import as_json, write_whole
from bench.gamemap import MODULES
from bench.judge import EQUAL, MODES
from bench.mutants import Mutants
from bench.prove import Prover
from bench.reach import survey
from bench.record import Recorder
from bench.session import REPOSITORY, Session, path_from
from bench.shrink import Shrinker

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


def _seeds(text: str) -> list[int]:
    return [_positive(each) for each in text.split(",")]


def _ranks(text: str) -> range:
    first, _, last = text.partition(":")
    found = range(int(first), int(last))
    if not found or found.start < 0:
        raise argparse.ArgumentTypeError("two ranks are expected, as 0:20, the second one left out")
    return found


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
    parser.add_argument("--seconds", type=float, help="most work per seed, 125,000 for a second whatever the clock says")
    parser.add_argument("--seed", type=_positive, help="first seed")
    parser.add_argument("--stop-at", action="append", default=[], metavar="function", help="with real callees, simulate this one")


def parser() -> argparse.ArgumentParser:
    shared = _shared()
    chosen = _for_functions(shared)
    whole = argparse.ArgumentParser(prog="python3 proof/run.py", description="Compare the game in C with its original code.")
    actions = whole.add_subparsers(dest="action", required=True, metavar="action")
    prove = actions.add_parser("prove", parents=[chosen], help="run both and compare")
    _add_budget(prove, MODES)
    prove.add_argument("--seeds", type=_seeds, metavar="1,2", help="play only these seeds of the plan, each one is kept until all are there")
    prove.add_argument("--fresh", action="store_true", help="prove again what is already proved")
    prove.add_argument("--within", type=float, default=240.0, help="seconds after which the command stops, 240 by default")
    prove.add_argument("--vectors", type=Path, help="folder outside every repository that receives the kept cases")
    actions.add_parser("check", parents=[chosen], help="compare the prototypes with the map, without running anything")
    mutants = actions.add_parser("mutants", parents=[chosen], help="plant faults in the C and see whether they are refused")
    mutants.add_argument("--count", type=_positive, help="faults judged per function, by default one place in ten, from 10 to 60")
    mutants.add_argument("--seed", type=_positive, help="seed of the draw")
    mutants.add_argument("--within", type=float, default=240.0, help="seconds after which the command stops, 240 by default")
    mutants.add_argument("--faults", type=_ranks, metavar="0:20", help="plant only these ranks of the draw, their answers are kept until all are there")
    mutants.add_argument("--fresh", action="store_true", help="plant again")
    shrink = actions.add_parser("shrink", parents=[chosen], help="find a difference and make it as small as possible")
    _add_budget(shrink, MODES[:1])
    actions.add_parser("record", parents=[chosen], help="write proof/<module>.json from the results at hand")
    reach = actions.add_parser("reach", parents=[shared], help="find the functions that the inputs cannot run")
    reach.add_argument("module", choices=MODULES)
    reach.add_argument("--out", type=Path, required=True, help="file that receives the list")
    return whole


def _line(report: dict[str, Any]) -> str:
    head = f"{report['name']:28} {report['mode']:9} {report['verdict']:9}"
    if report["mode"] == "mutants":
        told = f"{report['planted']} planted, {report['refused']} refused, {report['equivalent']} equivalent of {report['sites']} places"
        told += f"; every fault of a form: {', '.join(f'{count} {name}' for name, count in report['each'].items() if count)}" if report["each"]["places"] else ""
        told += f", {report['note']}" if report.get("note") else ""
    else:
        extra = " ".join(f"{name}={count}" for name, count in report["counts"].items())
        ours = f" ours {report['ours']}" if report["ours"] else ""
        told = f"{report['cases']} cases {report['reached']}/{report['outcomes']} outcomes{ours} cuts {report['cuts']} carries {report['carries']} {report['seconds']}s {extra}"
    unread = report.get("unread")
    if unread:
        told += f" {len(unread)} registers {'cleared' if report['verdict'] == EQUAL else 'not read so far'}: {', '.join(unread)}"
    kinds = [kind for kind in ("undefined", "endless") if report.get(kind)]
    only = [f"    {kind} {len(report[kind])}, never compared further: {', '.join(report[kind])}" for kind in kinds]
    only += [f"    unswept {len(report['unswept'])}, not compared at every rank: {', '.join(report['unswept'])}"] if report.get("unswept") else []
    held = " (held)" if report.get("held") else ""
    return "\n".join([f"{head} {told}{held}", *(f"    {reason}" for reason in report["reasons"]), *only])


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
    remarks = [*remarks_on(session.bench, session.names), *remarks_of_rows(session.bench, session.choice.states)]
    refused = sum(remark.is_refusal for remark in remarks)
    stale = Recorder(session).stale()
    if session.choice.json:
        rows = [{"kind": each.kind, "name": each.name, "text": each.text, "refused": each.is_refusal} for each in remarks]
        print(json.dumps({"schema": 1, "functions": len(session.names), "remarks": rows, "stale": stale}, indent=2))
    else:
        for remark in remarks:
            print(f"{'error' if remark.is_refusal else 'note'}: {remark}")
        for each in stale:
            print(f"error: STALE {each}")
        print(f"{len(session.names)} functions, {refused} refusals, {len(stale)} stale proofs")
    return FAILED if refused or stale else PASSED


def _shrink(session: Session) -> int:
    if len(session.names) != 1:
        raise Misused("name one function")
    told = Shrinker(session).run(session.names[0])
    print(json.dumps({"schema": 1, "lines": told}, indent=2) if session.choice.json else "\n".join(told or ["no difference"]))
    return FAILED if told else PASSED


def _record(session: Session) -> int:
    recorder = Recorder(session)
    written = recorder.run()
    if session.choice.json:
        print(json.dumps({"schema": 1, "written": written, "missing": recorder.missing}, indent=2))
    else:
        print("\n".join([*written, *(f"error: {each}" for each in recorder.missing)]))
    return FAILED if recorder.missing else PASSED


def _reach(session: Session) -> int:
    found = survey(session, session.choice.module)
    write_whole(session.choice.out, as_json(found))
    counts = {name: len(found[name]) for name in ("never_valid", "rarely_valid", "stack_filled")}
    told = {"module": found["module"], "functions": found["functions"], **counts}
    print(json.dumps(told, indent=2) if session.choice.json else " ".join(f"{name}={count}" for name, count in told.items()))
    return PASSED


def _act(choice: argparse.Namespace) -> int:
    session = Session(choice)
    if choice.action == "prove":
        choice.mode = choice.mode or list(MODES)
        return _reported(Prover(session).run(), choice.json)
    if choice.action == "mutants":
        return _reported(Mutants(session).run(), choice.json)
    if choice.action == "shrink":
        choice.mode = choice.mode or [MODES[0]]
        return _shrink(session)
    return {"check": _check, "record": _record, "reach": _reach}[choice.action](session)


def main(arguments: Sequence[str] | None = None) -> int:
    choice = parser().parse_args(arguments)
    try:
        return _act(choice)
    except Misused as error:
        print(f"error: {error}", file=sys.stderr)
        return MISUSED
    except (Refused, Unrun) as error:
        print(f"error: {error}", file=sys.stderr)
        return FAILED
