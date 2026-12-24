from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from functools import cached_property
from pathlib import Path

from batching.cut import Cut, cut_of
from batching.errors import Misused, Refused
from batching.files import as_json, write_whole
from batching.folder import Folder
from batching.gamemap import GameMap
from batching.listing import Images
from batching.order import ORDERS, ordered
from batching.prover import REPOSITORY, Prover, path_from
from batching.tables import missing_rows, pages_table, plan_document, plan_table
from batching.tree import Tree

PASSED, FAILED, MISUSED = 0, 1, 2
MOST_JOBS = 16
MOST_SECONDS = 235.0


def _within(text: str) -> float:
    value = float(text)
    if not 10 <= value <= MOST_SECONDS:
        raise argparse.ArgumentTypeError(f"from 10 to {MOST_SECONDS:.0f} seconds")
    return value


def _jobs(text: str) -> int:
    value = int(text)
    if not 1 <= value <= MOST_JOBS:
        raise argparse.ArgumentTypeError(f"from 1 to {MOST_JOBS}")
    return value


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
    bench.add_argument("--within", type=_within, default=220.0, help="seconds left to the proofs, 220 by default")
    return parts


def parser() -> argparse.ArgumentParser:
    parts = _parents()
    whole = argparse.ArgumentParser(prog="python3 batches/run.py", description="Cut the game into batches and prepare their folders.")
    actions = whole.add_subparsers(dest="action", required=True, metavar="action")
    batches = actions.add_parser("batches", parents=[parts["map"]], help="cut the map into batches, lowest level first")
    batches.add_argument("--order", choices=ORDERS, default=ORDERS[0], help="battle: overlay1 and what it calls first; calls: levels alone")
    batches.add_argument("--out", type=Path, help="file that receives the JSON document")
    batch = actions.add_parser("batch", parents=list(parts.values()), help="write the folder of a batch, or take it again")
    batch.add_argument("name", help="name given by batches")
    batch.add_argument("--at", type=Path, required=True, metavar="FOLDER", help="folder of the batch")
    batch.add_argument("--drafts", type=Path, help="folder of the drafts, code/ in the tree by default")
    batch.add_argument("--resume", action="store_true", help="compile, prove again and tell what is missing")
    batch.add_argument("--only", action="append", default=[], metavar="FUNCTION", help="with --resume, prove this one, repeat for several")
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
    if not choice.resume:
        pages = folder.create(choice.name, choice.source, choice.listed, choice.drafts or choice.tree / "code")
        rows = [{"page": str(page.path), "bytes": page.size, "lines": page.lines} for page in pages]
        _print(choice, {"schema": 1, "batch": choice.name, "pages": rows}, pages_table(pages))
        return PASSED
    if folder.batch().name != choice.name:
        raise Misused(f"{choice.at} is the folder of {folder.batch().name}")
    changed, missing = folder.changed(), missing_rows(folder.missing(choice.prover, choice.within, choice.only))
    told = [f"missing: {row.get('module', 'tree')} {row.get('address', '')} {row['name']}: {row['cause']}" for row in missing]
    lines = [f"changed: {name}" for name in changed] + told + [f"{len(folder.batch().functions)} functions, {len(missing)} missing"]
    _print(choice, {"schema": 1, "batch": choice.name, "changed": changed, "missing": missing}, lines)
    return FAILED if missing else PASSED


ACTIONS = {"batches": _batches, "batch": _batch}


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
