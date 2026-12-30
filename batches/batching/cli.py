from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable, Sequence
from functools import cached_property
from pathlib import Path

from batching.cut import Cut, cut_of
from batching.errors import Misused, Refused
from batching.files import as_json, write_whole
from batching.folder import Folder
from batching.gamemap import MODULES, GameMap, address_of
from batching.launch import bounded
from batching.listing import Images
from batching.model import model_of
from batching.order import ORDERS, ordered
from batching.prover import REPOSITORY, Prover, path_from
from batching.status import Reader
from batching.tables import missing_rows, pages_table, plan_document, plan_table, status_document, status_table
from batching.trap import LEAST_SECONDS, Trapper, trap_document, trap_table
from batching.tree import Tree

PASSED, FAILED, MISUSED = 0, 1, 2
MOST_JOBS = 16
MOST_SECONDS, USUAL_SECONDS = 235.0, 220.0


def _seconds(least: float) -> Callable[[str], float]:
    def read(text: str) -> float:
        value = float(text)
        if not least <= value <= MOST_SECONDS:
            raise argparse.ArgumentTypeError(f"from {least:.0f} to {MOST_SECONDS:.0f} seconds")
        return value

    return read


def _jobs(text: str) -> int:
    value = int(text)
    if not 1 <= value <= MOST_JOBS:
        raise argparse.ArgumentTypeError(f"from 1 to {MOST_JOBS}")
    return value


def _address(text: str) -> int:
    try:
        return address_of(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError("write 0x and eight lowercase digits") from error


class Choice(argparse.Namespace):
    @cached_property
    def game(self) -> GameMap:
        return GameMap(self.map)

    @cached_property
    def cut(self) -> Cut:
        return cut_of(self.game)

    @cached_property
    def source(self) -> Tree:
        return Tree(self.tree, self.game)

    @cached_property
    def listed(self) -> Images:
        if self.images is None:
            raise Misused("name the modules written by dqmj1-map images with --images or PLAYDQMJ1_IMAGES")
        return Images(self.images, self.game)

    @cached_property
    def prover(self) -> Prover:
        return Prover(self.bench, self.map, self.images, self.states, self.jobs)


def _parents() -> dict[str, argparse.ArgumentParser]:
    parts = {name: argparse.ArgumentParser(add_help=False) for name in ("map", "tree", "bench")}
    parts["map"].add_argument("--map", type=Path, default=REPOSITORY / "map", help="folder of the map")
    parts["map"].add_argument("--json", action="store_true", help="one JSON document on the standard output")
    images = path_from("PLAYDQMJ1_IMAGES")
    parts["map"].add_argument("--images", type=Path, default=images, help="modules written by dqmj1-map images, or PLAYDQMJ1_IMAGES")
    parts["tree"].add_argument("--tree", type=Path, default=Path(), help="tree of the game in C, the current folder by default")
    bench = parts["bench"]
    bench.add_argument("--bench", type=Path, default=REPOSITORY / "proof/run.py", help="program that compares the C with the game")
    bench.add_argument("--states", type=Path, default=path_from("PLAYDQMJ1_STATES"), help="folder of states, or PLAYDQMJ1_STATES")
    bench.add_argument("--jobs", type=_jobs, default=3, help="processes of the bench, 3 by default")
    return parts


def parser() -> argparse.ArgumentParser:
    parts = _parents()
    whole = argparse.ArgumentParser(prog="python3 batches/run.py", description="Cut the game into batches and follow their proof.")
    actions = whole.add_subparsers(dest="action", required=True, metavar="action")
    batches = actions.add_parser("batches", parents=[parts["map"]], help="cut the map into batches, lowest level first")
    batches.add_argument("--order", choices=ORDERS, default=ORDERS[0], help="battle: overlay1 and what it calls first; calls: levels alone")
    batches.add_argument("--out", type=Path, help="file that receives the JSON document")
    batch = actions.add_parser("batch", parents=list(parts.values()), help="write the folder of a batch, or take it again")
    batch.add_argument("name", help="name given by batches")
    batch.add_argument("--at", type=Path, required=True, metavar="FOLDER", help="folder of the batch")
    batch.add_argument("--drafts", type=Path, help="folder of the drafts, code/ in the tree by default")
    batch.add_argument("--resume", action="store_true", help="compile, prove again and tell what is missing")
    batch.add_argument("--within", type=_seconds(10), help="with --resume, most seconds that the command takes, 220 by default")
    batch.add_argument("--only", action="append", default=[], metavar="FUNCTION", help="with --resume, prove this one, repeat for several")
    trap = actions.add_parser("trap", parents=[parts["map"], parts["bench"]], help="copy a proved batch with hidden faults")
    trap.add_argument("--at", type=Path, required=True, metavar="FOLDER", help="folder of the proved batch")
    trap.add_argument("--copy", type=Path, required=True, help="folder that the reviewer receives")
    trap.add_argument("--answer", type=Path, required=True, help="file that says what was planted, outside the copy")
    trap.add_argument("--seed", type=int, default=1, help="seed of the draw, 1 by default")
    trap.add_argument("--faults", type=int, choices=(2, 3), default=3, help="faults to plant, 3 by default")
    told = "most seconds that the command takes, 220 by default"
    trap.add_argument("--within", type=_seconds(LEAST_SECONDS), default=USUAL_SECONDS, help=told)
    status = actions.add_parser("status", parents=list(parts.values()), help="read the state of every function from its evidence")
    status.add_argument("--folders", type=Path, help="folder that holds the folders of the batches at work")
    status.add_argument("--reach", type=Path, action="append", default=[], help="list written by the bench, repeat for several")
    status.add_argument("--order", choices=ORDERS, default=ORDERS[0], help="order of the batches")
    pick = actions.add_parser("pick", parents=[parts["map"], parts["tree"]], help="table of what changes between repeated bodies")
    pick.add_argument("module", choices=MODULES)
    pick.add_argument("address", type=_address)
    return whole


def _print(choice: Choice, document: object, lines: Sequence[str]) -> None:
    sys.stdout.write(as_json(document) if choice.json else "".join(f"{line}\n" for line in lines))


def _batches(choice: Choice) -> int:
    ranked = ordered(choice.cut, choice.order)
    document = plan_document(choice.cut, ranked, choice.order, choice.game.digests)
    if choice.out is not None:
        write_whole(choice.out, as_json(document))
    _print(choice, document, plan_table(choice.cut, ranked))
    return PASSED


def _batch(choice: Choice) -> int:
    folder = Folder(choice.at, choice.game, choice.cut)
    if choice.only and not choice.resume:
        raise Misused("--only goes with --resume")
    if choice.within is not None and not choice.resume:
        raise Misused("--within goes with --resume")
    within = choice.within or USUAL_SECONDS
    if not choice.resume:
        pages = folder.create(choice.name, choice.source, choice.listed, choice.drafts or choice.tree / "code")
        rows = [{"page": str(page.path), "bytes": page.size, "lines": page.lines} for page in pages]
        _print(choice, {"schema": 1, "batch": choice.name, "pages": rows}, pages_table(pages))
        return PASSED
    if folder.batch().name != choice.name:
        raise Misused(f"{choice.at} is the folder of {folder.batch().name}")
    with bounded(within, choice.at):
        changed, missing = folder.changed(), missing_rows(folder.missing(choice.prover, within, choice.only))
    told = [f"missing: {row.get('module', 'tree')} {row.get('address', '')} {row['name']}: {row['cause']}" for row in missing]
    lines = [f"changed: {name}" for name in changed] + told + [f"{len(folder.batch().functions)} functions, {len(missing)} missing"]
    _print(choice, {"schema": 1, "batch": choice.name, "changed": changed, "missing": missing}, lines)
    return FAILED if missing else PASSED


def _trap(choice: Choice) -> int:
    started = time.monotonic()
    with bounded(choice.within, choice.at):
        folder = Folder(choice.at, choice.game, choice.cut)
        left = choice.within - (time.monotonic() - started)
        trapped = Trapper(folder, choice.prover, choice.listed, choice.seed, choice.faults, left).run(choice.copy, choice.answer)
    _print(choice, trap_document(trapped), trap_table(trapped))
    return PASSED


def _status(choice: Choice) -> int:
    reader = Reader(choice.game, choice.cut, choice.prover)
    status = reader.read(choice.source, choice.folders, ordered(choice.cut, choice.order), choice.reach)
    _print(choice, status_document(status), status_table(status))
    return PASSED if status.is_sound else FAILED


def _pick(choice: Choice) -> int:
    place = choice.module, choice.address
    if place not in choice.cut.scope.functions:
        raise Misused(f"{choice.module} {choice.address:#010x} is not a function of the game")
    group = choice.cut.group(place)
    if len(group) < 2:
        raise Refused("the map", 0, f"{choice.module} {choice.address:#010x} is not repeated")
    model = model_of(choice.game, choice.listed, group)

    def name(at: tuple[str, int]) -> str:
        function = choice.game.function(at)
        return choice.source.name(at) or (function.identity if function else f"{at[0].replace('-', '_')}_{at[1]:08x}")

    _print(choice, model.as_rows(), model.shown(name))
    return PASSED


ACTIONS = {"batches": _batches, "batch": _batch, "trap": _trap, "status": _status, "pick": _pick}


def main(arguments: Sequence[str] | None = None) -> int:
    choice = parser().parse_args(arguments, Choice())
    try:
        return ACTIONS[choice.action](choice)
    except Misused as error:
        print(f"error: {error}", file=sys.stderr)
        return MISUSED
    except Refused as error:
        print(f"error: {error}", file=sys.stderr)
        return FAILED
    except OSError as error:
        print(f"error: {error}", file=sys.stderr)
        return FAILED
