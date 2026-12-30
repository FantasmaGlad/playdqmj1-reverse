from __future__ import annotations

import shutil
from collections.abc import Iterable
from pathlib import Path

from batching.csource import edited
from batching.errors import Rejected
from batching.faults import Fault
from batching.files import digest_of, read_bytes, read_text, write_whole
from batching.launch import launch
from batching.prover import Prover
from batching.reasons import SEPARATOR, Reasons
from batching.tree import BUILD, LARGEST_FILE, Tree

RESULTS = Path(BUILD) / "proof"


class Scratch:
    def __init__(self, root: Path, model: Tree, seed: int) -> None:
        self.root, self.model, self.reasons = root, model, Reasons(model, seed)
        kept = root / RESULTS
        for path in (*root.iterdir(), *(root / BUILD).glob("*")) if root.is_dir() else ():
            if path not in (kept, kept.parent):
                shutil.rmtree(path) if path.is_dir() else path.unlink()
        model.copy(root)
        if not (root / RESULTS).exists() and (model.root / RESULTS).is_dir():
            shutil.copytree(model.root / RESULTS, root / RESULTS)
        self.held: set[Path] = set()

    def plant(self, faults: Iterable[Fault], with_rows: bool = True) -> bool:
        chosen = list(faults)
        edits = tuple(edit for fault in chosen for edit in fault.edits)
        places = [(edit.path, edit.start) for edit in edits]
        rows = [(fault, *row) for fault in chosen for row in fault.rows] if with_rows else []
        if len(set(places)) != len(places):
            return False
        lists = {path: read_text(self.model.root / path).splitlines() for path in {path for _, path, _ in rows}}
        reasons = {fault: self.reasons.reason(fault) for fault in chosen if fault.rows}
        for fault, path, key in rows:
            reason = reasons[fault]
            if reason is None or any(row.partition(SEPARATOR)[0] == key for row in lists[path]):
                return False
            lists[path].append(f"{key}{SEPARATOR}{reason}")
        texts = {path: read_text(self.model.root / path) for path in {edit.path for edit in edits}}
        changed = edited(texts, edits) | {path: "".join(f"{row}\n" for row in sorted(found)) for path, found in lists.items()}
        for path in self.held - changed.keys():
            write_whole(self.root / path, read_text(self.model.root / path))
        for path, text in changed.items():
            write_whole(self.root / path, text)
        self.held = set(changed)
        return True

    def objects(self) -> dict[str, str] | None:
        made = launch(["make", "--silent", "--no-print-directory", "all"], self.root)
        if made.code:
            return None
        found = (path for path in sorted((self.root / BUILD).rglob("*.o")) if RESULTS not in path.relative_to(self.root).parents)
        return {str(path.relative_to(self.root)): digest_of(read_bytes(path, LARGEST_FILE)) for path in found}


def refusals_of(prover: Prover, scratch: Scratch) -> set[str]:
    try:
        return set(prover.check(scratch.root).refusals)
    except Rejected:
        return {""}
