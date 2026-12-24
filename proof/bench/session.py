from __future__ import annotations

import argparse
import functools
from pathlib import Path

from bench.bounds import Bounds
from bench.errors import Misused
from bench.gamemap import GameMap
from bench.program import Program
from bench.states import Images
from bench.symbols import Symbols
from bench.tree import Tree
from bench.workbench import Bench

REPOSITORY = Path(__file__).resolve().parents[2]


class Session:
    def __init__(self, choice: argparse.Namespace) -> None:
        self.choice = choice
        self.game = GameMap(choice.map)

    @functools.cached_property
    def tree(self) -> Tree:
        return Tree(self.choice.tree, self.choice.cc)

    @functools.cached_property
    def bench(self) -> Bench:
        tree = self.tree
        symbols = Symbols(tree.root, self.game)
        bounds = Bounds(tree.root, self.game, symbols)
        return Bench(self.game, Images(Path("unset"), self.game), symbols, bounds, Program(tree, self.game, symbols))

    @functools.cached_property
    def names(self) -> list[str]:
        written = self.bench.program.functions(self.choice.module)
        unknown = [name for name in self.choice.names if name not in written]
        if unknown:
            raise Misused(f"not written in C{f' in {self.choice.module}' if self.choice.module else ''}: {', '.join(unknown)}")
        found = [name for name in written if name in self.choice.names] if self.choice.names else written
        if not found:
            raise Misused("no function to prove")
        return found
