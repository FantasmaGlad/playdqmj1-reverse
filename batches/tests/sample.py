from __future__ import annotations

import contextlib
import hashlib
import io
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any
from unittest import TestCase

from batching.cli import main
from batching.cut import Cut, cut_of
from batching.gamemap import MODULES, GameMap
from batching.prover import Prover
from batching.tree import Tree

STARTS = {"arm9": 0x02000000, "arm9-itcm": 0x01FF8000, "overlay0": 0x02184B40, "overlay1": 0x02184B40, "overlay2": 0x02184B40}
RETURN, ZERO = 0xE12FFF1E, 0xE3A00000
FLOW: dict[str, Any] = {
    "arguments": [], "stack_arguments": [], "uncertain_arguments": [], "result": ["word"], "result_read": "no", "result_high": [],
    "result_high_read": "no", "jumps": [], "unreached": [],
}
MAKEFILE = """FLAGS := -mcpu=arm946e-s -marm -O2 -ffreestanding -fno-inline-functions -fno-inline-small-functions -Wall -Werror -Iinclude
SOURCES := $(sort $(wildcard */*.c))
OBJECTS := $(SOURCES:%.c=build/%.o)
all: $(OBJECTS)
build/%.o: %.c $(wildcard include/*.h)
\t@mkdir -p $(@D)
\t@arm-none-eabi-gcc $(FLAGS) -c $< -o $@
"""
TYPES = """typedef unsigned char u8;
typedef signed char s8;
typedef unsigned short u16;
typedef signed short s16;
typedef unsigned int u32;
"""


def call(at: int, target: int) -> int:
    return 0xEB000000 | (target - at - 8) >> 2 & 0xFFFFFF


class Sample:
    def __init__(self, case: TestCase) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="batches-test-"))
        case.addCleanup(shutil.rmtree, self.root)
        self.map, self.images, self.tree = self.root / "map", self.root / "images", self.root / "tree"
        self.rows: dict[str, list[dict[str, Any]]] = {module: [] for module in MODULES}
        self.origins: dict[tuple[str, int], str] = {}
        self.flows: dict[tuple[str, int], dict[str, Any]] = {}
        self.accesses: dict[tuple[str, int], list[dict[str, Any]]] = {}
        self.words: dict[str, dict[int, int]] = {module: {} for module in MODULES}
        self.pilot = self.root / "pilot.txt"
        self.pilot.write_text("")

    def function(self, module: str, address: int, size: int = 8, origin: str = "game", **more: Any) -> tuple[str, int]:
        words = more.pop("words", [ZERO] * (size // 4 - 1) + [RETURN])
        self.words[module] |= {address + 4 * rank: word for rank, word in enumerate(words)}
        calls = [{"module": target, "address": f"{at:#010x}"} for target, at in more.pop("calls", [])]
        signature = hashlib.sha256(str(more.pop("body", (module, address))).encode()).hexdigest()
        self.flows[module, address] = more.pop("flow", {})
        self.accesses[module, address] = more.pop("accesses", [])
        row = {"address": f"{address:#010x}", "size": 4 * len(words), "mode": more.pop("mode", "arm"), "signature": signature}
        self.rows[module].append({**row, "calls": calls, "reads": [], "writes": [], **more})
        self.origins[module, address] = origin
        return module, address

    def write(self, path: str, text: str) -> None:
        place = self.root / path
        place.parent.mkdir(parents=True, exist_ok=True)
        place.write_text(text)

    def _save(self, module: str, start: int) -> None:
        end = max(self.words[module], default=start - 4) + 4
        content = b"".join(self.words[module].get(at, 0).to_bytes(4, "little") for at in range(start, end, 4))
        (self.images / f"{module}.bin").write_bytes(content)
        image = {"address": f"{start:#010x}", "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        places = [(module, int(row["address"], 16)) for row in self.rows[module]]
        notes = [
            {"address": f"{at:#010x}", "id": f"known_{at:08x}", "origin": {"value": self.origins[module, at]}, "summary": "Known."}
            for module, at in places
            if self.origins[module, at] != "unknown"
        ]
        documents = {
            "facts": {"image": image, "functions": self.rows[module]},
            "notes": {"entries": notes},
            "flow": {"functions": [{"address": f"{at:#010x}", **FLOW, **self.flows[module, at]} for _, at in places]},
            "accesses": {"functions": [{"address": f"{at:#010x}", "accesses": self.accesses[module, at]} for _, at in places]},
        }
        for name, document in documents.items():
            self.write(f"map/{module}/{name}.json", json.dumps({"schema": 1, "module": module, **document}))

    def save(self) -> None:
        self.images.mkdir(exist_ok=True)
        for module, start in STARTS.items():
            self._save(module, start)

    def game(self) -> GameMap:
        self.save()
        return GameMap(self.map)

    def cut(self) -> Cut:
        return cut_of(self.game(), self.pilot)

    def plant_tree(self, symbols: dict[str, list[tuple[str, int]]], files: dict[str, str]) -> Tree:
        for module in MODULES:
            rows = sorted(symbols.get(module, []), key=lambda row: (row[1], row[0]))
            self.write(f"tree/rom/eur/{module}.sym", "".join(f"{name} {at:#010x}\n" for name, at in rows))
        for name in ("ranges", "domains", "infeasible", "justified"):
            self.write(f"tree/rom/eur/{name}.txt", "")
        self.write("tree/Makefile", MAKEFILE)
        self.write("tree/include/types.h", f"#pragma once\n{TYPES}")
        for name, text in files.items():
            self.write(f"tree/{name}", text)
        return Tree(self.tree, self.game())

    def script(self, **script: Any) -> Path:
        shutil.copyfile(Path(__file__).with_name("bench.py"), self.root / "run.py")
        (self.root / "script.json").write_text(json.dumps(script))
        return self.root / "run.py"

    def prover(self, **script: Any) -> Prover:
        return Prover(self.script(**script), self.map, None, None, 1)


def ran(*arguments: str) -> tuple[int, str, str]:
    output, errors = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
        try:
            code = main(arguments)
        except SystemExit as stopped:
            code = stopped.code if isinstance(stopped.code, int) else 2
    return code, output.getvalue(), errors.getvalue()
