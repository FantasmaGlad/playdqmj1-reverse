from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from bench.answers import parted
from bench.carried import digest_of, part_of_row, row_of_part
from bench.errors import Refused, Unreadable
from bench.files import as_json, read_json, write_whole
from bench.joint import TOGETHER
from bench.judge import Part
from bench.results import FAULTS, Results, Row
from bench.trials import witness_of

LARGEST_PIECE = 32 << 20
PIECE = "part-"
PLANTED = re.compile(r"refused|survived [0-9a-f]{16}|same code|does not compile|given to a callee|in another function|open [0-9a-f]{64}")
STEPPED = re.compile(r"survived|open|kept [0-9a-f]{16}(?: \d{1,9})*")
LONGEST_RANK = 20


def _ignored(path: Path, cause: object) -> None:
    print(f"note: {path} is ignored and played again: {cause}", file=sys.stderr)


def _is_step(told: str) -> bool:
    if STEPPED.fullmatch(told):
        return True
    try:
        return witness_of(told) is not None or all([*map(type, line)] == [str, int, str] for line in json.loads(told))
    except (ValueError, TypeError, KeyError, RecursionError):
        return False


def is_an_answer(rank: str, answer: Any) -> bool:
    if not rank.isdecimal() or len(rank) > LONGEST_RANK or not isinstance(answer, str):
        return False
    told = parted(answer)[0]
    return PLANTED.fullmatch(told) is not None or int(rank) >= TOGETHER and _is_step(told)


class Pieces(Results):
    def _piece(self, name: str, mode: str, seed: int) -> Path:
        return self._path(name, f"{mode}.{PIECE}{seed}")

    @staticmethod
    def _read(path: Path) -> Row | None:
        if not path.exists():
            return None
        try:
            row = read_json(path, LARGEST_PIECE)
            if not isinstance(row, dict) or row.get("digest") != digest_of(row.get("content")):
                raise Unreadable("its content is not the one that was written")
        except (Refused, ValueError, RecursionError) as error:
            _ignored(path, error)
            return None
        return row

    def _of_piece(self, name: str, mode: str, plan: Row, seed: int, touched: Iterable[str]) -> list[Any]:
        return [self.key(name, sorted(touched)), plan, self._extra(name, mode), seed]

    def keep_piece(self, name: str, mode: str, plan: Row, seed: int, part: Part) -> None:
        content = row_of_part(part)
        row = {"of": self._of_piece(name, mode, plan, seed, part.touched), "digest": digest_of(content), "content": content}
        write_whole(self._piece(name, mode, seed), as_json(row))

    def held_piece(self, name: str, mode: str, plan: Row, seed: int) -> Part | None:
        path = self._piece(name, mode, seed)
        row = self._read(path)
        if row is None:
            return None
        try:
            part = part_of_row(row["content"])
        except Unreadable as error:
            _ignored(path, error)
            return None
        if row.get("of") != self._of_piece(name, mode, plan, seed, part.touched):
            _ignored(path, "it is of another code, another plan or other conditions")
            return None
        return part

    def drop_pieces(self, name: str, mode: str, seeds: Iterable[int]) -> None:
        for seed in seeds:
            self._piece(name, mode, seed).unlink(missing_ok=True)

    def _shares(self, name: str) -> list[Path]:
        whole = self._path(name, FAULTS)
        return sorted(whole.parent.glob(f"{whole.stem}.{PIECE}*.json"))

    def keep_share(self, name: str, drawn: str, ranks: range, answers: dict[int, str]) -> None:
        content = {str(rank): answer for rank, answer in sorted(answers.items())}
        row = {"of": self._of(name, drawn), "digest": digest_of(content), "content": content}
        write_whole(self._path(name, f"{FAULTS}.{PIECE}{ranks.start}-{ranks.stop}"), as_json(row))

    def shared_answers(self, name: str, drawn: str) -> dict[int, str]:
        found: dict[int, str] = {}
        for path in self._shares(name):
            row = self._read(path)
            if row is None:
                continue
            content = row["content"]
            if row.get("of") != self._of(name, drawn):
                _ignored(path, "it is of another code, another draw or other conditions")
            elif not isinstance(content, dict) or not all(map(is_an_answer, content, content.values())):
                _ignored(path, "not the answers to planted faults")
            else:
                found |= {int(rank): answer for rank, answer in content.items()}
        return found | self.answers(name, drawn)

    def gather_answers(self, name: str, drawn: str, answers: dict[int, str]) -> None:
        self.keep_answers(name, drawn, answers)
        for path in self._shares(name):
            path.unlink(missing_ok=True)
