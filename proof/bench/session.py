from __future__ import annotations

import argparse
import functools
import os
from pathlib import Path

from bench.bounds import Bounds
from bench.callees import verify
from bench.errors import Misused
from bench.gamemap import GameMap
from bench.judge import Judge
from bench.program import Program
from bench.states import Images, State, extract, state_for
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
    def images(self) -> Images:
        folder = self.choice.images
        if folder is None:
            if self.choice.rom is None:
                raise Misused("name the rom with --rom or PLAYDQMJ1_ROM_EUR, or its extracted modules with --images")
            folder = extract(self.choice.rom, REPOSITORY / "Cargo.toml", self.workshop)
        return Images(folder, self.game)

    @property
    def workshop(self) -> Path:
        if self.choice.action == "reach":
            return self.choice.out.parent
        return self.tree.workshop

    @functools.cached_property
    def bench(self) -> Bench:
        tree = self.tree
        symbols = Symbols(tree.root, self.game)
        bounds = Bounds(tree.root, self.game, symbols)
        is_dry = self.choice.action == "check"
        images = Images(Path("unset"), self.game) if is_dry else self.images
        return Bench(self.game, images, symbols, bounds, Program(tree, self.game, symbols))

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

    def state(self, module: str) -> State:
        if module not in self._states:
            if self.choice.states is None:
                raise Misused("name the folder of states with --states or PLAYDQMJ1_STATES")
            self._states[module] = state_for(self.choice.states, module, self.images, self.choice.state)
        return self._states[module]

    @functools.cached_property
    def _states(self) -> dict[str, State]:
        return {}

    def judge(self, name: str) -> Judge:
        state = self.state(self.bench.symbols.by_name[name].module)
        verify(self.bench, state, name)
        return Judge(self.bench, state)


def path_from(variable: str) -> Path | None:
    given = os.environ.get(variable)
    return Path(given) if given else None
