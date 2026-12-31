from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest import TestCase

from bench.bounds import Bounds
from bench.elf import read_elf
from bench.gamemap import GameMap
from bench.judge import PLANS, REAL, Judge, Plan, Trial
from bench.program import Program
from bench.search import Budget
from bench.states import DTCM, ITCM, MAIN, Images, State
from bench.symbols import Symbols
from bench.tree import Tree
from bench.workbench import Bench
from tests.needs import COMPILER

BASE = 0x02000000
ZEROED = 0x184B40
VARIABLE = 0x02100000
FLAGS = (
    "-mcpu=arm946e-s -marm -mfloat-abi=soft -mabi=aapcs -mthumb-interwork -O2 -std=gnu11 -ffreestanding -nostdinc "
    "-fno-builtin -ffunction-sections -fdata-sections -fno-tree-loop-distribute-patterns -fno-inline-functions "
    "-fno-inline-small-functions -fno-inline-functions-called-once -fno-ipa-ra -fno-ipa-icf -fno-ipa-cp -fno-ipa-sra "
    "-fno-ipa-pure-const -fno-ipa-modref -fwrapv -fno-strict-aliasing -Wall -Wextra -Werror -Iinclude"
)
TYPES = """typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef signed char s8;
typedef signed short s16;
typedef signed int s32;
typedef signed long long s64;
typedef _Bool bool;
"""
FLOW: dict[str, Any] = {
    "arguments": [], "stack_arguments": [], "uncertain_arguments": [], "result": ["word"], "result_read": "no",
    "result_high": [], "result_high_read": "no", "jumps": [], "unreached": [],
}
BRANCH_AND_LINK = 0xEB
PLACE = re.compile(r"\s*\.word\s+([\w.]+)$")
SET = re.compile(r"^\.set (\w+), (\w+)$", re.MULTILINE)
NOTED = re.compile(r"\s*\.(global|file|ident|cpu|arch|fpu|eabi_attribute|text|syntax|arm|section)\b")


@dataclass(frozen=True)
class Limits:
    seeds: int | None = None
    seconds: float = 100.0
    most: int | None = None


USUAL = Limits()


class Sample:
    def __init__(self, case: TestCase) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="proof-test-"))
        case.addCleanup(shutil.rmtree, self.root)
        self.tree, self.map, self.images = self.root / "tree", self.root / "map", self.root / "images"
        self.functions: dict[str, int] = {}
        self.write("Makefile", f"flags:\n\t@echo '{FLAGS}'\nfingerprints:\n\t@cat fingerprints.json\n")
        self.write("include/types.h", TYPES)
        for name in ("ranges", "domains", "infeasible", "justified"):
            self.write(f"rom/eur/{name}.txt", "")

    def write(self, name: str, text: str) -> None:
        path = self.tree / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def _assembled(self, text: str) -> tuple[bytes, dict[str, tuple[int, int]]]:
        source, made = self.root / "original.s", self.root / "original.o"
        source.write_text(f".syntax unified\n.cpu arm946e-s\n.text\n.arm\n{text}\n")
        subprocess.run([COMPILER, "-c", str(source), "-o", str(made)], check=True, capture_output=True)
        elf = read_elf("original.o", made.read_bytes())
        section = elf.section(".text")
        self.objects = [(symbol.value, symbol.size) for symbol in elf.symbols if symbol.kind == 1]
        assert section is not None and not section.relocations
        starts = sorted((symbol.value & ~1, symbol.name) for symbol in elf.symbols if symbol.kind == 2)
        ends = [*(start for start, _ in starts[1:]), section.size]
        return section.content, {name: (start, end) for (start, name), end in zip(starts, ends, strict=True)}

    def original(self, text: str, flows: dict[str, dict[str, Any]], data: dict[str, int] | None = None) -> None:
        content, spans = self._assembled(text)
        facts, rows, accesses = [], [], []
        for name, (start, end) in spans.items():
            flow = dict(flows.get(name, {}))
            mode = flow.pop("mode", "arm")
            touched = {kind: flow.pop(kind, []) for kind in ("reads", "writes")}
            address = f"{BASE + start:#010x}"
            accesses.append({"address": address, "accesses": flow.pop("accesses", [])})
            facts.append({
                "address": address, "size": end - start, "mode": mode,
                "signature": hashlib.sha256(content[start:end]).hexdigest(), "calls": self._calls(content, start, end),
                **{kind: [{"module": "arm9", "address": f"{each:#010x}"} for each in found] for kind, found in touched.items()},
            })
            rows.append({"address": address, **FLOW, **{key: self._placed(value, start) for key, value in flow.items()}})
        self._module("arm9", content, BASE, facts, rows)
        (self.map / "arm9/accesses.json").write_text(json.dumps({"functions": accesses}))
        for module, start in (("arm9-itcm", ITCM), ("overlay0", 0x02184B40), ("overlay1", 0x02184B40), ("overlay2", 0x02184B40)):
            self._module(module, b"", start, [], [])
            self.write(f"rom/eur/{module}.sym", "")
        self.functions = {name: BASE + start for name, (start, _) in spans.items()}
        named = sorted((address, name) for name, address in {**self.functions, **(data or {})}.items())
        self.write("rom/eur/arm9.sym", "".join(f"{name} {address:#010x}\n" for address, name in named))
        memory = bytearray(0x400000)
        memory[: len(content)] = content
        self.state = State("sample", ("arm9", "arm9-itcm"), ((MAIN, bytes(memory)), (ITCM, bytes(0x8000)), (DTCM, bytes(0x4000))))

    def compiled(self, text: str, flows: dict[str, dict[str, Any]], extra: str = "") -> None:
        source, made = self.root / "first.c", self.root / "first.s"
        source.write_text(TYPES + text)
        flags = [each for each in FLAGS.split() if each not in ("-ffunction-sections", "-Iinclude") and not each.startswith("-fno-inline")]
        subprocess.run([COMPILER, *flags, "-Os", "-w", "-S", str(source), "-o", str(made)], check=True, capture_output=True)
        lines = [line for line in made.read_text().splitlines() if not NOTED.match(line)]
        named, held = ({line.split()[1].rstrip(",") for line in lines if kind in line} for kind in ("%function", "%object"))
        lines = [f"\t.word\t{BASE:#x} + {word[1]} - .Lbegin" if (word := PLACE.match(line)) and word[1] in held else line for line in lines]
        text = "\n".join([".Lbegin:", *lines, extra])
        _, spans = self._assembled(text)
        held = {name: [{"address": at - low, "size": size} for at, size in self.objects if low <= at < high] for name, (low, high) in spans.items()}
        data = {name: int(value, 0) for name, value in SET.findall(extra)}
        self.original(text, {name: {"unreached": held.get(name, [])} | flows.get(name, {}) for name in named}, data)

    @staticmethod
    def _placed(value: Any, start: int) -> Any:
        if not isinstance(value, list):
            return value
        fields = ("address", "first")
        return [
            {key: f"{BASE + start + each[key]:#010x}" if key in fields else each[key] for key in each} if isinstance(each, dict) else each
            for each in value
        ]

    @staticmethod
    def _calls(content: bytes, start: int, end: int) -> list[dict[str, str]]:
        found = []
        for at in range(start, end, 4):
            word = int.from_bytes(content[at : at + 4], "little")
            if word >> 24 == BRANCH_AND_LINK:
                far = (word & 0xFFFFFF) - ((word & 0x800000) << 1) << 2
                found.append({"module": "arm9", "address": f"{BASE + at + 8 + far:#010x}"})
        return found

    def _module(self, name: str, content: bytes, start: int, facts: list, rows: list) -> None:
        folder = self.map / name
        folder.mkdir(parents=True, exist_ok=True)
        self.images.mkdir(exist_ok=True)
        digest = hashlib.sha256(content).hexdigest()
        image = {"address": f"{start:#010x}", "size": len(content), "zeroed": ZEROED - len(content), "sha256": digest}
        (folder / "facts.json").write_text(json.dumps({"image": image, "functions": facts}))
        (folder / "flow.json").write_text(json.dumps({"functions": rows}))
        (folder / "accesses.json").write_text(json.dumps({"functions": []}))
        (self.images / f"{name}.bin").write_bytes(content)

    def ours(self, text: str, name: str = "game/ours.c") -> None:
        self.write(name, f'#include "types.h"\n{text}')

    def bench(self) -> Bench:
        game = GameMap(self.map)
        symbols = Symbols(self.tree, game)
        bounds = Bounds(self.tree, game, symbols)
        program = Program(Tree(self.tree, COMPILER), game, symbols)
        return Bench(game, Images(self.images, game), symbols, bounds, program)

    def judge(self) -> Judge:
        return Judge(self.bench(), self.state)

    def trial(
        self, name: str, mode: str = "simulated", cases: int = 1500, stops: Sequence[str] = (), limits: Limits = USUAL,
    ) -> Trial:
        plan = PLANS[mode]
        budget = Budget(cases, limits.seconds, plan.budget.work, plan.budget.most if limits.most is None else limits.most)
        return self.judge().try_out(name, mode, Plan(plan.seeds[: limits.seeds], budget, min(cases, 500 if mode == REAL else cases)), tuple(stops))

    def verdict(self, name: str, mode: str = "simulated", cases: int = 1500) -> str:
        return self.trial(name, mode, cases).report.verdict
