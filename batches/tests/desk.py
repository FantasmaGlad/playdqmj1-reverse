from __future__ import annotations

import unittest
from collections.abc import Iterable

from batching.cut import cut_of
from batching.folder import Folder
from batching.listing import Images
from tests.sample import Sample

START = 0x02184B40
SIZE = 2052
NAMES = ("one", "two", "three", "four")


class Desk(unittest.TestCase):
    def setUp(self) -> None:
        sample = self.sample = Sample(self)
        self.places = [sample.function("overlay1", START + SIZE * rank, SIZE) for rank in range(len(NAMES))]
        symbols = {"overlay1": [(name, at) for name, (_, at) in zip(NAMES, self.places, strict=True)]}
        header = "".join(f"int {name}(void);\n" for name in NAMES)
        self.tree = sample.plant_tree(symbols, {"include/game.h": header})
        self.game, self.cut = self.tree.game, cut_of(self.tree.game, sample.pilot)
        self.names = [batch.name for batch in self.cut.batches]

    def write(self, names: Iterable[str], tree: str = "tree") -> None:
        for name in names:
            self.sample.write(f"{tree}/battle/{name}.c", f'#include "game.h"\nint {name}(void)\n{{\n\treturn 1;\n}}\n')

    def create(self, rank: int, name: str = "work") -> Folder:
        folder = Folder(self.sample.root / "folders" / name, self.game, self.cut)
        folder.create(self.names[rank], self.tree, Images(self.sample.images, self.game), self.sample.tree / "code")
        return folder
