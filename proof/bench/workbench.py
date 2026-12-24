from __future__ import annotations

from dataclasses import dataclass

from bench.bounds import Bounds
from bench.gamemap import GameMap
from bench.program import Program
from bench.states import Images
from bench.symbols import Symbols


@dataclass(frozen=True)
class Bench:
    game: GameMap
    images: Images
    symbols: Symbols
    bounds: Bounds
    program: Program
