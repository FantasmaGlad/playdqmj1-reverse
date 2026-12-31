from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping

from bench.parsed import File
from bench.source import Edit
from bench.widths import Typed, types_in

type Own = tuple[File, str, int, int]


class Pointed:
    def __init__(self, files: list[File], own: list[Own], used: Collection[str], named: Mapping[str, tuple[int, bool]]) -> None:
        self.files, self.used, self.named = files, used, named
        self.spans = {file.path: [(each.head(first)[0], last) for each, _, first, last in own if each is file] for file in files}

    def _of(self, file: File, parts: list[tuple[int, int]], at: int, count: int, wanted: Typed) -> Iterator[tuple[str, Edit]]:
        if len(parts) != count:
            return
        for found in types_in(file.tokens, *parts[at], self.named):
            if found.width == wanted.width and file.tokens[found.last].text != "*":
                yield file.path, file.edit(found.first, found.last, found.width.widened().text)

    def given(self, at: int, count: int, wanted: Typed, aimed: Collection[tuple[File, int]]) -> Iterator[tuple[str, Edit]]:
        for file, first in aimed:
            yield from self._of(file, list(file.parts(file.opening(first - 2))), at, count, wanted)
        for file in self.files:
            for rank in range(len(file.tokens) - 5):
                if [each.text for each in file.tokens[rank : rank + 2]] != ["(", "*"] or [each.text for each in file.tokens[rank + 3 : rank + 5]] != [")", "("]:
                    continue
                is_own = any(low <= rank < last for low, last in self.spans[file.path])
                if is_own or file.tokens[rank + 2].text in self.used:
                    yield from self._of(file, list(file.parts(rank + 4)), at, count, wanted)
