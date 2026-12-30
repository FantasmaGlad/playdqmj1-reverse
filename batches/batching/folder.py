from __future__ import annotations

import os
import shutil
import time
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from batching.cut import Batch, Cut
from batching.errors import Refused
from batching.files import as_json, read_json, write_whole
from batching.gamemap import GameMap, Place
from batching.listing import Images
from batching.model import Model, model_of
from batching.page import Pages
from batching.prover import Prover, Verdict
from batching.tree import Tree

TREE, READ, CARD = Path("tree"), Path("read"), "batch.json"
LARGEST_CARD = 16 << 20
MOST_SHOWN = 12
NOT_ASKED = "not asked for, so not judged"
FAULTS_LATER = "faults are planted once every function asked for is equal"
FIELDS = frozenset(("schema", "batch", "functions", "map", "tree"))


@dataclass(frozen=True)
class Page:
    path: Path
    place: Place
    size: int
    lines: int


@dataclass(frozen=True)
class Missing:
    place: Place | None
    name: str
    cause: str
    is_waiting: bool = False
    reasons: tuple[str, ...] = ()


def page_name(place: Place) -> str:
    return f"{place[0]}-{place[1]:#010x}.txt"


def rows_of_functions(batch: Batch) -> list[dict[str, str]]:
    return [{"module": module, "address": f"{address:#010x}"} for module, address in batch.places]


def write_pages(folder: Path, cut: Cut, batch: Batch, pages: Pages, images: Images, has_draft: bool) -> list[Page]:
    listings, models = images.listings(batch.functions), dict[Place, Model]()
    written = []
    for function in sorted(batch.functions, key=lambda each: (cut.levels[each.place], each.place)):
        group = cut.group(function.place)
        key = group[0].place
        if len(group) > 1 and key not in models:
            models[key] = model_of(pages.game, images, group)
        text = pages.page(listings[function.place], models.get(key), batch, has_draft)
        path = folder / page_name(function.place)
        write_whole(path, text)
        written.append(Page(path, function.place, len(text.encode()), text.count("\n")))
    rows = [f"{batch.name}: {len(written)} functions, {batch.size} bytes, {sum(page.size for page in written)} bytes to read"]
    rows += ["Callees come first. Bytes and lines of the page, then the function."]
    rows += ["u8 r: a load, with its sign. 8 w: a store of 8 bits, which says no sign. [0x1f8*]: an unknown index of that step."]
    for page in written:
        doubt = "  DOUBTFUL" if page.place in cut.scope.doubtful else ""
        rows.append(f"{page.size:7} {page.lines:5}  {page.path.name}  {pages.name(page.place)}{doubt}")
    write_whole(folder / "index.txt", "\n".join(rows) + "\n")
    return written


class Folder:
    def __init__(self, root: Path, game: GameMap, cut: Cut) -> None:
        self.root, self.game, self.cut = root, game, cut

    @property
    def tree(self) -> Tree:
        return Tree(self.root / TREE, self.game)

    def create(self, name: str, tree: Tree, images: Images, drafts: Path) -> list[Page]:
        batch = self.cut.batch(name)
        if self.root.exists():
            raise Refused(self.root, 0, "already there, take it again with --resume or name another folder")
        partial = self.root.with_name(f"{self.root.name}.partial")
        if partial.exists():
            shutil.rmtree(partial)
        tree.copy(partial / TREE)
        pages = write_pages(partial / READ, self.cut, batch, Pages(self.game, self.cut, tree, drafts), images, True)
        card = {"schema": 1, "batch": name, "functions": rows_of_functions(batch), "map": self.game.digests, "tree": tree.fingerprints()}
        write_whole(partial / CARD, as_json(card))
        os.rename(partial, self.root)
        return [Page(self.root / READ / page.path.name, page.place, page.size, page.lines) for page in pages]

    def card(self) -> dict[str, Any]:
        path = self.root / CARD
        card = read_json(path, LARGEST_CARD)
        if not isinstance(card, dict) or card.get("schema") != 1:
            raise Refused(path, 0, "not the card of a batch")
        if card.keys() != FIELDS:
            told = ", ".join(sorted(map(str, card.keys() ^ FIELDS)))
            raise Refused(path, 0, f"{told}: a card holds no state and no other field, the state comes from the evidence")
        if card["map"] != self.game.digests:
            raise Refused(path, 0, "written for another map, create the batch again")
        if card["functions"] != rows_of_functions(self.cut.batch(card["batch"])):
            raise Refused(path, 0, f"its functions are not those of {card['batch']}")
        return card

    def batch(self) -> Batch:
        return self.cut.batch(self.card()["batch"])

    def changed(self) -> list[str]:
        before, now = self.card()["tree"], self.tree.fingerprints()
        return sorted(name for name in before.keys() | now.keys() if before.get(name) != now.get(name))

    def missing(self, prover: Prover, within: float, only: Sequence[str] = (), has_faults: bool = True) -> list[Missing]:
        started, batch, tree = time.monotonic(), self.batch(), self.tree
        written = tree.written()
        unknown = set(only) - {written[place].name for place in batch.places if place in written}
        if unknown:
            raise Refused(self.root, 0, f"{', '.join(sorted(unknown))}: not written in C in this batch")
        names = {written[place].name: place for place in batch.places if place in written}
        found = [Missing(place, tree.name(place) or "", "not written in C") for place in batch.places if place not in written]
        checked = prover.check(tree.root)
        refused = [Missing(names.get(name), name, cause) for name, causes in checked.refusals.items() for cause in causes]
        asked = [name for name in names if not only or name in only]
        silent = [Missing(place, name, NOT_ASKED) for name, place in names.items() if name not in asked]
        unproven = _unproven(prover, tree.root, asked, within - (time.monotonic() - started), has_faults)
        return found + refused + silent + [replace(each, place=names.get(each.name)) for each in unproven]


def _told(reasons: tuple[str, ...]) -> str:
    if not reasons:
        return ""
    more = [f"and {len(reasons) - MOST_SHOWN} more"] if len(reasons) > MOST_SHOWN else []
    return f", {len(reasons)} reason{'s' if len(reasons) > 1 else ''}: {'; '.join([*reasons[:MOST_SHOWN], *more])}"


def _causes(verdicts: list[Verdict]) -> list[Missing]:
    refused = [each for each in verdicts if not each.is_equal]
    return [Missing(None, each.name, f"{each.mode} {each.word}{_told(each.reasons)}", each.is_waiting, each.reasons) for each in refused]


def _unproven(prover: Prover, tree: Path, names: list[str], within: float, has_faults: bool) -> list[Missing]:
    if not names:
        return []
    started = time.monotonic()
    found = _causes(prover.prove(tree, names, max(1.0, within)))
    if not has_faults:
        return found
    if found:
        return [*found, Missing(None, "", FAULTS_LATER)]
    found = _causes(prover.mutants(tree, names, max(1.0, within - (time.monotonic() - started))))
    known = {each.name for each in found}
    for row in prover.record(tree, names):
        name, _, cause = row.partition(": ")
        if name not in names:
            raise Refused(prover.program, 0, f"record names {name}, which nobody asked for")
        if name not in known:
            found.append(Missing(None, name, f"evidence not written: {cause}"))
    return found
