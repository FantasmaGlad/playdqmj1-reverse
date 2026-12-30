from __future__ import annotations

import hashlib
import os
import re
import shutil
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
from os.path import normpath
from pathlib import Path
from typing import Any

from batching.errors import Late, Misused, Refused
from batching.faults import HIDDEN, JUSTIFIED, SEEN, Fault, Planter
from batching.files import as_json, read_json, read_text, write_whole
from batching.folder import CARD, READ, TREE, Folder, Missing, rows_of_functions, write_pages
from batching.listing import Images
from batching.page import Pages
from batching.proofs import Proofs
from batching.prover import MODES, SIMULATED, Prover, Verdict
from batching.scratch import Scratch, refusals_of
from batching.tree import STAMP, Tree

FEWEST = 2
MOST_PROBES = 24
PROBE_CASES = 2000
DELIVERY, LEAST_LEFT, LEAST_SECONDS = 20.0, 5.0, 40.0
LARGEST_PROGRESS = 16 << 20
TOLD = "bench.txt"
EQUAL_LINE, AGAIN_LINE = "equal", "to run again"
INCLUDED = re.compile(r'^[ \t]*#[ \t]*include[ \t]*"([^"]+)"', re.MULTILINE)
UNPUBLISHED = frozenset(("objects.lock",))


@dataclass(frozen=True)
class Planted:
    fault: Fault
    verdicts: tuple[Verdict, ...]
    proof: str

    @property
    def is_seen(self) -> bool:
        return bool(self.verdicts)


@dataclass(frozen=True)
class Trapped:
    batch: str
    seed: int
    planted: tuple[Planted, ...]
    to_run_again: tuple[str, ...]


class Unfinished(Refused):
    pass


def _finished(verdicts: Sequence[Verdict | Missing], root: Path) -> None:
    late = sum(each.is_waiting for each in verdicts)
    if late:
        raise Unfinished(root, 0, f"{late} proofs are waiting, give the same command again to go on")


def _is_inside(path: Path, folder: Path) -> bool:
    return path.resolve().is_relative_to(folder.resolve())


def _is_progress(kept: Any) -> bool:
    if not isinstance(kept, dict) or not isinstance(kept.get("tried"), dict) or not isinstance(kept.get("proved"), bool):
        return False
    lists = [rows for rows in kept["tried"].values() if rows is not None]
    if any(not isinstance(rows, list) for rows in lists):
        return False
    return all(isinstance(row, list) and list(map(type, row)) == [str, str] for rows in lists for row in rows)


class Trapper:
    def __init__(self, folder: Folder, prover: Prover, images: Images, seed: int, faults: int, within: float) -> None:
        self.folder, self.prover, self.images = folder, prover, images
        self.seed, self.wanted, self.end = seed, faults, time.monotonic() + within
        self.batch = folder.batch()

    def _left(self) -> float:
        left = self.end - DELIVERY - time.monotonic()
        if left < LEAST_LEFT:
            raise Late(self.folder.root)
        return left

    def run(self, copy: Path, answer: Path) -> Trapped:
        workshop = answer.with_name(f"{answer.name}.work")
        if _is_inside(answer, copy) or any(_is_inside(each, self.folder.root) for each in (copy, answer)):
            raise Misused("the copy and the answer stay apart, and outside the folder of the batch")
        progress = self._progress(workshop / "progress.json")
        for each in (copy,) if progress["proved"] else (copy, answer):
            if each.exists():
                raise Refused(each, 0, "already there")
        if not progress["proved"]:
            missing = self.folder.missing(self.prover, self._left(), has_faults=False)
            refused = [each for each in missing if not each.is_waiting]
            if refused:
                raise Refused(self.folder.root, 0, f"not proved, {refused[0].name}: {refused[0].cause}")
            _finished(missing, self.folder.root)
            progress["proved"] = True
            write_whole(workshop / "progress.json", as_json(progress))
        tree = self.folder.tree
        written = tree.written()
        planter = Planter(self.folder.game, tree, written, self.images.listings(self.batch.functions))
        scratch = Scratch(workshop / "tree", tree, self.seed)
        names = [written[place].name for place in self.batch.places]
        proofs = Proofs(planter, self.images)
        trapped = self._settled(scratch, planter.every(), names, proofs, progress, workshop / "progress.json")
        partial = self._partial(scratch, trapped, names, copy)
        self._compile(partial / TREE, workshop / "delivered")
        write_whole(answer, as_json(trap_document(trapped)))
        os.rename(partial, copy)
        shutil.rmtree(workshop)
        return trapped

    def _progress(self, path: Path) -> dict[str, Any]:
        start = {"batch": self.batch.name, "seed": self.seed, "tree": self.folder.tree.fingerprints()}
        start |= {"map": self.folder.game.digests, "bench": self.prover.fingerprint()}
        if path.is_file():
            kept = read_json(path, LARGEST_PROGRESS)
            if not _is_progress(kept):
                raise Refused(path, 0, "not what a trap has kept, remove it to start again")
            if all(kept.get(name) == value for name, value in start.items()):
                return kept
        return {**start, "proved": False, "tried": {}}

    def _ranked(self, faults: list[Fault], family: str) -> list[Fault]:
        def draw(fault: Fault) -> str:
            return hashlib.sha256(f"{self.seed} {fault.identity} {fault.rows}".encode()).hexdigest()

        return sorted((fault for fault in faults if fault.family == family), key=draw)

    def _drawn(self, families: tuple[str, ...]) -> list[str]:
        return sorted(families, key=lambda family: hashlib.sha256(f"{self.seed} {family}".encode()).digest())

    def _chosen(self, scratch: Scratch, faults: list[Fault], progress: dict[str, Any], path: Path) -> list[tuple[str, Fault]]:
        hidden, seen = self._drawn(HIDDEN), self._drawn(SEEN)
        chosen: list[tuple[str, Fault]] = []
        for families, is_shared in (([*hidden, *hidden, *seen], False), ([seen[0], *hidden, *hidden, seen[1]], False), ([*seen, *seen], True)):
            chosen = self._gathered(scratch, faults, progress, path, families, is_shared)
            if len(chosen) >= FEWEST:
                return chosen
        raise Refused(self.folder.root, 0, f"only {len(chosen)} fault could be planted, take another seed or another batch")

    def _gathered(
        self, scratch: Scratch, faults: list[Fault], progress: dict[str, Any], path: Path, families: list[str], is_shared: bool
    ) -> list[tuple[str, Fault]]:
        chosen: list[tuple[str, Fault]] = []
        for family in families:
            kept = [fault for _, fault in chosen]
            if family in SEEN and len(kept) >= FEWEST or len(kept) == self.wanted:
                break
            for fault in self._ranked(faults, family)[:MOST_PROBES]:
                key = f"{fault.identity} {fault.rows} after {[each.identity for each in kept]}"
                if fault in kept or not is_shared and any({fault.function, *fault.touched} & {each.function, *each.touched} for each in kept):
                    continue
                if key not in progress["tried"]:
                    found = self._probed(scratch, kept, fault)
                    progress["tried"][key] = None if found is None else [[str(at), row] for at, row in found.rows]
                    write_whole(path, as_json(progress))
                known = progress["tried"][key]
                if known is not None:
                    chosen.append((key, replace(fault, rows=tuple((Path(at), row) for at, row in known))))
                    break
        return chosen

    def _settled(
        self, scratch: Scratch, faults: list[Fault], names: list[str], proofs: Proofs, progress: dict[str, Any], path: Path
    ) -> Trapped:
        while True:
            kept = self._chosen(scratch, faults, progress, path)
            trapped = self._judged(scratch, [fault for _, fault in kept], names, proofs)
            wrong = [key for (key, fault), each in zip(kept, trapped.planted, strict=True) if each.is_seen != (fault.family in SEEN)]
            if not wrong:
                return trapped
            progress["tried"].update(dict.fromkeys(wrong))
            write_whole(path, as_json(progress))

    def _probed(self, scratch: Scratch, kept: list[Fault], fault: Fault) -> Fault | None:
        self._left()
        scratch.plant(kept)
        before = scratch.objects()
        if before is None:
            raise Refused(scratch.root, 0, "the faults kept so far do not compile together")
        if not fault.touched or not scratch.plant([*kept, fault], with_rows=False):
            return None
        after = scratch.objects()
        if after is None or after == before and fault.family != JUSTIFIED:
            return None
        if fault.family in SEEN:
            return fault if scratch.plant([fault]) and self._is_refused(scratch, fault) else None
        return self._typed(scratch, kept, fault)

    def _verdicts(self, scratch: Scratch, names: Sequence[str], modes: Sequence[str] = MODES) -> list[Verdict]:
        found = self.prover.prove(scratch.root, names, self._left(), modes, PROBE_CASES)
        _finished(found, self.folder.root)
        return found

    def _is_refused(self, scratch: Scratch, fault: Fault) -> bool:
        return any(verdict.word == "DIVERGES" for verdict in self._verdicts(scratch, fault.touched, (SIMULATED,)))

    def _typed(self, scratch: Scratch, kept: list[Fault], fault: Fault) -> Fault | None:
        if fault.family == JUSTIFIED and fault.function not in refusals_of(self.prover, scratch):
            return None
        if not scratch.plant([*kept, fault]) or refusals_of(self.prover, scratch):
            return None
        return fault if all(verdict.is_equal for verdict in self._verdicts(scratch, fault.touched)) else None

    def _judged(self, scratch: Scratch, faults: list[Fault], names: list[str], proofs: Proofs) -> Trapped:
        scratch.plant(faults)
        verdicts = self.prover.prove(scratch.root, names, self._left())
        _finished(verdicts, self.folder.root)
        refused = [verdict for verdict in verdicts if not verdict.is_equal]
        strange = {each.name for each in refused} - {name for fault in faults for name in fault.touched}
        if strange:
            raise Refused(self.folder.root, 0, f"{min(strange)} is refused and no fault touches it")
        planted = tuple(Planted(fault, tuple(each for each in refused if each.name in fault.touched), proofs.told(fault)) for fault in faults)
        seen = {each.name for each in refused}
        others = sorted(set(names) - seen, key=lambda name: hashlib.sha256(f"{self.seed} {name}".encode()).digest())
        return Trapped(self.batch.name, self.seed, planted, tuple(sorted(seen | set(others[: len(seen)]))))

    def _added(self) -> frozenset[str]:
        tree, before = self.folder.tree, self.folder.card()["tree"]
        added = [path for path in tree.files() if str(path) not in before]
        code = [path for path in tree.files() if path.suffix in (".c", ".h")]
        included = {found for path in code for found in _included(path, read_text(tree.root / path))}
        return frozenset(str(path) for path in added if not _is_source(path, included))

    def _compile(self, tree: Path, place: Path) -> None:
        if place.exists():
            shutil.rmtree(place)
        Tree(tree, self.folder.game).copy(place)
        Tree(place, self.folder.game).written()

    def _partial(self, scratch: Scratch, trapped: Trapped, names: list[str], copy: Path) -> Path:
        partial = copy.with_name(f"{copy.name}.partial")
        if partial.exists():
            shutil.rmtree(partial)
        planted = Tree(scratch.root, self.folder.game)
        planted.copy(partial / TREE, UNPUBLISHED | self._added())
        for path in (partial / TREE).rglob("*"):
            path.chmod(0o755 if path.is_dir() else 0o644)
        delivered = Tree(partial / TREE, self.folder.game)
        pages = Pages(self.folder.game, self.folder.cut, delivered, partial)
        write_pages(partial / READ, self.folder.cut, self.batch, pages, self.images, has_draft=False)
        card = {"schema": 1, "batch": self.batch.name, "functions": rows_of_functions(self.batch)}
        write_whole(partial / CARD, as_json(card | {"map": self.folder.game.digests, "tree": delivered.fingerprints()}))
        rows = (f"{name}  {AGAIN_LINE if name in trapped.to_run_again else EQUAL_LINE}\n" for name in sorted(names))
        write_whole(partial / TOLD, "".join(rows))
        for path in _deepest_first(partial):
            os.utime(path, (STAMP, STAMP))
        return partial


def _included(path: Path, text: str) -> Iterator[Path]:
    for name in INCLUDED.findall(text):
        yield from (Path(normpath(folder / name)) for folder in (path.parent, Path("include")))


def _is_source(path: Path, included: set[Path]) -> bool:
    return path.suffix == ".c" or path.suffix == ".h" and path in included


def _deepest_first(root: Path) -> Iterator[Path]:
    yield from sorted(root.rglob("*"), key=lambda path: -len(path.parts))
    yield root


def trap_document(trapped: Trapped) -> dict[str, Any]:
    faults = []
    for each in trapped.planted:
        edits = [{"path": str(edit.path), "at": edit.start, "old": edit.old, "new": edit.new} for edit in each.fault.edits]
        rows = [{"path": str(path), "row": row} for path, row in each.fault.rows]
        faults.append({
            "family": each.fault.family, "function": each.fault.function, "told": each.fault.told, "proof": each.proof,
            "edits": edits, "rows": rows,
            "touched": list(each.fault.touched), "seen": each.is_seen, "verdicts": [str(verdict) for verdict in each.verdicts],
        })
    again = list(trapped.to_run_again)
    return {"schema": 1, "batch": trapped.batch, "seed": trapped.seed, "faults": faults, "to_run_again": again}


def trap_table(trapped: Trapped) -> list[str]:
    lines = []
    for each in trapped.planted:
        seen = "seen" if each.is_seen else "NOT SEEN"
        lines.append(f"{seen} by the bench: {each.fault.family}, {each.fault.function}: {each.fault.told}")
        lines.append(f"  {each.proof}")
        lines += [f"  {path}: {row}" for path, row in each.fault.rows]
        lines += [f"  {verdict}" for verdict in each.verdicts]
    unseen = sum(not each.is_seen for each in trapped.planted)
    return [*lines, f"{trapped.batch}: {len(trapped.planted)} faults, {unseen} that the bench does not see"]
