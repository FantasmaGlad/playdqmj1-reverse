from __future__ import annotations

import bisect
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any

from bench.errors import Refused
from bench.files import read_bytes, read_json

MODULES = ("arm9", "arm9-itcm", "overlay0", "overlay1", "overlay2")
OVERLAYS = frozenset(MODULES[2:])
FILES = ("facts.json", "flow.json", "accesses.json")
LARGEST_MAP = 32 << 20
MOST_CASES = 4096
DIVISIONS = (0x020273E8, 0x020275F4)
HELPERS = {
    "__aeabi_dadd": 0x02025274, "__aeabi_d2f": 0x0202558C, "__aeabi_d2iz": 0x02025690, "__aeabi_d2uiz": 0x020256DC,
    "__aeabi_i2d": 0x02025768, "__aeabi_ui2d": 0x020257A8, "__aeabi_dmul": 0x020257E4, "__aeabi_drsub": 0x02025CE4,
    "__aeabi_dsub": 0x02025CFC, "__aeabi_fadd": 0x020260B0, "__aeabi_dcmpgt": 0x020262D4, "__aeabi_dcmple": 0x0202636C,
    "__aeabi_dcmplt": 0x02026410, "__aeabi_dcmpeq": 0x020264AC, "__aeabi_fcmpge": 0x020265C4, "__aeabi_fcmpgt": 0x02026620,
    "__aeabi_fcmple": 0x0202667C, "__aeabi_fcmplt": 0x020266E4, "__aeabi_fcmpeq": 0x02026740, "__aeabi_fdiv": 0x0202681C,
    "__aeabi_f2d": 0x02026BD4, "__aeabi_f2iz": 0x02026C58, "__aeabi_f2uiz": 0x02026C8C, "__aeabi_i2f": 0x02026CCC,
    "__aeabi_ui2f": 0x02026D14, "__aeabi_fmul": 0x02026D5C, "__aeabi_frsub": 0x02026F3C, "__aeabi_fsub": 0x02026F48,
    "__aeabi_ddiv": 0x020277F0,
}
UNNAMED = (0x02026538, 0x020267A8, 0x02026810, 0x020277D8)
PURE = tuple(("arm9", address) for address in (*DIVISIONS, *HELPERS.values(), *UNNAMED))

type Place = tuple[str, int]


@dataclass(frozen=True)
class Jump:
    address: int
    cases: int
    first: int
    lowest: int


@dataclass(frozen=True)
class Flow:
    arguments: tuple[int, ...]
    stack: tuple[int, ...]
    uncertain: tuple[tuple[str, str], ...]
    result: tuple[str, ...]
    result_read: str
    high_read: str
    jumps: tuple[Jump, ...]
    unreached: tuple[tuple[int, int], ...]
    unusual: tuple[str, ...]

    @property
    def words(self) -> int:
        if self.stack:
            return 5 + max(self.stack)
        return 1 + max(self.arguments, default=-1)


@dataclass(frozen=True)
class Function:
    module: str
    address: int
    size: int
    is_thumb: bool
    signature: str
    calls: frozenset[tuple[str | None, int]]
    reads: frozenset[int]
    writes: frozenset[int]
    flow: Flow

    @property
    def place(self) -> Place:
        return self.module, self.address

    @property
    def end(self) -> int:
        return self.address + self.size


@dataclass(frozen=True)
class Reach:
    bytes: int
    is_whole: bool


@dataclass(frozen=True)
class Extent:
    start: int
    size: int
    zeroed: int
    sha256: str

    @property
    def end(self) -> int:
        return self.start + self.size + self.zeroed


class Module:
    def __init__(self, name: str, extent: Extent, functions: dict[int, Function]) -> None:
        self.name, self.extent, self.functions = name, extent, functions

    @cached_property
    def starts(self) -> list[int]:
        return sorted(self.functions)

    @property
    def code(self) -> tuple[int, int]:
        return self.starts[0], self.functions[self.starts[-1]].end

    def owner(self, address: int) -> Function | None:
        rank = bisect.bisect_right(self.starts, address) - 1
        if rank < 0:
            return None
        found = self.functions[self.starts[rank]]
        return found if address < found.end else None


def _flow(row: dict[str, Any]) -> Flow:
    jumps = tuple(
        Jump(int(each["address"], 16), each["cases"], int(each["first"], 16), each["lowest"]) for each in row["jumps"]
    )
    if any(not 0 < jump.cases <= MOST_CASES for jump in jumps):
        raise ValueError("a jump without a sensible number of cases")
    return Flow(
        tuple(int(name[1:]) for name in row["arguments"]),
        tuple(row["stack_arguments"]),
        tuple((each["argument"], each["reason"]) for each in row["uncertain_arguments"]),
        tuple(row["result"]),
        row["result_read"],
        row["result_high_read"],
        jumps,
        tuple((int(each["address"], 16), each["size"]) for each in row["unreached"]),
        tuple(row.get("unusual_registers", ())),
    )


def _function(module: str, row: dict[str, Any], flow: Flow) -> Function:
    return Function(
        module,
        int(row["address"], 16),
        row["size"],
        row["mode"] == "thumb",
        row["signature"],
        frozenset((call["module"], int(call["address"], 16)) for call in row["calls"]),
        frozenset(int(cell["address"], 16) for cell in row["reads"]),
        frozenset(int(cell["address"], 16) for cell in row["writes"]),
        flow,
    )


class GameMap:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._modules: dict[str, Module] = {}
        self._accesses: dict[str, dict[int, list[dict[str, Any]]]] = {}

    @cached_property
    def digest(self) -> str:
        whole = hashlib.sha256()
        for path in (self.folder / module / name for module in MODULES for name in FILES):
            whole.update(hashlib.sha256(read_bytes(path, LARGEST_MAP)).digest())
        return whole.hexdigest()

    def module(self, name: str) -> Module:
        if name not in MODULES:
            raise Refused(self.folder, 0, f"{name} is not a module of the ARM9")
        if name not in self._modules:
            self._modules[name] = self._read(name)
        return self._modules[name]

    def function(self, place: Place) -> Function | None:
        return self.module(place[0]).functions.get(place[1])

    def is_constant(self, module: str) -> Callable[[int, int], bool]:
        modules = [self.module(name) for name in dict.fromkeys(("arm9", module))]
        extents = [(each.extent.start, each.extent.start + each.extent.size) for each in modules]
        written = frozenset().union(*(function.writes for each in modules for function in each.functions.values()))

        def holds(address: int, size: int) -> bool:
            is_read = any(low <= address and address + size <= high for low, high in extents)
            return is_read and not any(at in written for at in range(address - 3, address + size))

        return holds

    def pure(self) -> tuple[tuple[int, int], ...]:
        todo: list[Place] = list(PURE)
        found: dict[Place, tuple[int, int]] = {}
        while todo:
            place = todo.pop()
            function = self.function(place)
            if place in found or function is None:
                continue
            found[place] = function.address, function.end
            todo.extend((module or place[0], address) for module, address in function.calls)
        joined: list[tuple[int, int]] = []
        for start, end in sorted(found.values()):
            if joined and joined[-1][1] == start:
                start = joined.pop()[0]
            joined.append((start, end))
        return tuple(joined)

    def reach(self, function: Function, word: int) -> Reach:
        rows = self._accesses_of(function.module).get(function.address, [])
        try:
            is_whole = not function.calls and all(row["base"]["kind"] != "unknown" for row in rows)
            named = f"r{word}" if word < 4 else f"stack{word - 4}"
            mine = [row for row in rows if row["base"].get("argument") == named]
            ends = [int(row["offset"], 16) + row["width"] for row in mine]
            return Reach(max(ends, default=0), is_whole and not any(row["steps"] for row in mine))
        except (KeyError, TypeError, ValueError, AttributeError) as error:
            raise Refused(self.folder / function.module / "accesses.json", 0, f"not the accesses of a module: {error!r}") from error

    def _accesses_of(self, name: str) -> dict[int, list[dict[str, Any]]]:
        if name not in self._accesses:
            path = self.folder / name / "accesses.json"
            try:
                rows = read_json(path, LARGEST_MAP)["functions"]
                self._accesses[name] = {int(row["address"], 16): row["accesses"] for row in rows}
            except (KeyError, TypeError, ValueError) as error:
                raise Refused(path, 0, f"not the accesses of a module: {error!r}") from error
        return self._accesses[name]

    def _read(self, name: str) -> Module:
        path = self.folder / name / "facts.json"
        facts = read_json(path, LARGEST_MAP)
        flows = self._flows(name)
        try:
            image = facts["image"]
            extent = Extent(int(image["address"], 16), image["size"], image["zeroed"], image["sha256"])
            functions = {}
            for row in facts["functions"]:
                address = int(row["address"], 16)
                if address not in flows:
                    raise Refused(path, 0, f"{row['address']} is not in flow.json")
                functions[address] = _function(name, row, flows[address])
        except (KeyError, TypeError, ValueError) as error:
            raise Refused(path, 0, f"not the facts of a module: {error!r}") from error
        return Module(name, extent, functions)

    def _flows(self, name: str) -> dict[int, Flow]:
        path = self.folder / name / "flow.json"
        try:
            return {int(row["address"], 16): _flow(row) for row in read_json(path, LARGEST_MAP)["functions"]}
        except (KeyError, TypeError, ValueError) as error:
            raise Refused(path, 0, f"not the flow of a module: {error!r}") from error
