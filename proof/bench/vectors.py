from __future__ import annotations

import gzip
import json
import subprocess
from pathlib import Path

from bench.case import Access, Call, Case, Outcome
from bench.errors import Misused
from bench.files import write_whole
from bench.search import with_new_processors
from bench.subject import Subject


def folder_for(folder: Path, tree: Path) -> Path:
    place = folder.resolve()
    if any(parent.joinpath(".git").exists() and _is_followed(parent, place) for parent in (place, *place.parents)):
        raise Misused(f"{folder} is followed by git: vectors hold values of the game")
    if place.is_relative_to(tree):
        raise Misused(f"{folder} is inside the tree: vectors hold values of the game")
    return place


def _is_followed(repository: Path, place: Path) -> bool:
    ignored = subprocess.run(["git", "-C", str(repository), "check-ignore", "-q", str(place / "vector")], check=False)
    return ignored.returncode != 0


def _event(event: Call | Access) -> dict:
    if isinstance(event, Access):
        return {"kind": event.kind, "address": event.address, "size": event.size, "value": event.value}
    arguments = [value if isinstance(value, int) else {"stack": value[1]} for value in event.arguments]
    return {"kind": "call", "callee": event.callee, "arguments": arguments, "memory": sorted(event.memory.items())}


def _row(subject: Subject, case: Case, outcome: Outcome) -> dict:
    cells = [[address, size, subject.original.given(address, size)] for address, size in subject.original.reads]
    return {
        "registers": case.registers,
        "stack": case.stack,
        "answers": case.answers,
        "fills": [fill.hex() for fill in case.fills],
        "devices": case.devices,
        "read": cells,
        "result": outcome.result,
        "high": outcome.high,
        "events": [_event(event) for event in outcome.events],
        "written": sorted(outcome.memory.items()),
    }


def write_vectors(folder: Path, subject: Subject, cases: list[Case]) -> int:
    rows = []

    def play() -> None:
        for case in cases:
            _, outcome = subject.settled(case)
            if not outcome.fault:
                rows.append(json.dumps(_row(subject, case, outcome), separators=(",", ":")))

    with_new_processors(subject, play)
    content = gzip.compress("".join(f"{row}\n" for row in rows).encode(), mtime=0)
    write_whole(folder / subject.function.module / f"{subject.function.address:#010x}.jsonl.gz", content)
    return len(rows)
