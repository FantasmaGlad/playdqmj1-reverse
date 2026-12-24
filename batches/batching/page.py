from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from batching.cut import Batch, Cut
from batching.files import read_text
from batching.gamemap import Function, GameMap, Place, shown
from batching.listing import Listing
from batching.model import Model
from batching.tree import Tree

LONGEST_SUMMARY = 160
MOST_CALLERS = 12
FARTHEST = 0x1000
WIDTHS = {1: ("u8", "s8"), 2: ("u16", "s16"), 4: ("u32", "u32")}


def _access_type(access: dict[str, Any]) -> str:
    names = WIDTHS.get(access["width"])
    if names is None:
        return f"{access['width']} bytes"
    if access["write"] and access["width"] < 4:
        return names[0].replace("u", "")
    return names[bool(access["signed"])]


class Pages:
    def __init__(self, game: GameMap, cut: Cut, tree: Tree, drafts: Path) -> None:
        self.game, self.cut, self.tree, self.drafts = game, cut, tree, drafts
        self.callers: dict[tuple[str | None, int], list[Function]] = defaultdict(list)
        for each in game.every():
            for target in dict.fromkeys(each.calls):
                self.callers[target].append(each)

    def name(self, place: Place) -> str:
        known = self.tree.name(place)
        if known is not None:
            return known
        function = self.game.function(place)
        return function.identity if function is not None else f"{place[0].replace('-', '_')}_{place[1]:08x}"

    def page(self, listing: Listing, model: Model | None, batch: Batch, has_draft: bool) -> str:
        function = listing.function
        repeated = [] if model is None else model.shown(self.name, {function.place, *batch.places})
        is_twin = model is not None and function.place != model.place and model.place in batch.places
        parts = [
            self._head(function),
            self._callees(function),
            self._memory(function),
            repeated,
            self._called_from(function),
            ["INSTRUCTIONS those of the first body"] if is_twin else self._instructions(listing),
            self._draft(function) if has_draft and not is_twin else [],
        ]
        return "\n\n".join("\n".join(part) for part in parts if part) + "\n"

    def _flow(self, place: Place) -> str:
        flow = self.game.flow(place)
        received = [*flow["arguments"], *(f"stack{rank}" for rank in flow["stack_arguments"])]
        told = [f"receives {', '.join(received) or 'nothing'}"]
        told += [f"{each['argument']} uncertain ({each['reason']})" for each in flow["uncertain_arguments"]]
        told += [f"{each} read before it is set, which no prototype says" for each in flow.get("unusual_registers", ())]
        told.append(f"leaves {' or '.join(flow['result']) or 'nothing, never returns'} in r0, read by a caller: {flow['result_read']}")
        if flow["result_high_read"] != "no":
            told.append(f"r1 {' or '.join(flow['result_high'])}, read by a caller: {flow['result_high_read']}")
        return "; ".join(told)

    def _head(self, function: Function) -> list[str]:
        rows = [f"{self.name(function.place)}  {shown(function.place)}  {function.size} bytes  level {self.cut.levels[function.place]}"]
        rows.append(self._flow(function.place))
        if function.place in self.cut.scope.doubtful:
            rows.append("DOUBTFUL: the map gives it no origin, it only stands between functions of the game")
        rows.append(function.summary)
        declared = self.tree.declarations.get(self.name(function.place))
        if declared is not None:
            rows.append(f"declared in {declared.path}: {declared.shown}")
        return [row for row in rows if row]

    def _callees(self, function: Function) -> list[str]:
        rows = ["CALLS"]
        for (module, address), count in Counter(function.calls).items():
            if module is None:
                rows.append(f"{address:#010x}: several overlays may answer, the map does not say which")
                continue
            place, name = (module, address), self.name((module, address))
            declared, known = self.tree.declarations.get(name), self.game.function(place)
            told = declared.shown if declared is not None else f"{name}: not declared in include/"
            rows.append(f"{told}  [{shown(place)}{f', {count} calls' if count > 1 else ''}]")
            if known is None:
                rows.append("  not a function of the map")
                continue
            summary = known.summary[:LONGEST_SUMMARY] if declared is None else ""
            rows.append(f"  {self._flow(place)}; origin {known.origin}{f'; {summary}' if summary else ''}")
        return rows if len(rows) > 1 else ["CALLS nothing"]

    def _base(self, base: dict[str, Any]) -> str:
        if base["kind"] == "argument":
            return base["argument"]
        if "address" not in base:
            return f"({base['kind']})"
        place = base["module"], int(base["address"], 16)
        if base["kind"] == "result":
            return f"{self.name(place)}()" if place[0] else f"{base['address']}()"
        name = self._datum(place)
        return f"*{name}" if base["kind"] == "loaded" else name

    def _datum(self, place: tuple[str | None, int]) -> str:
        if place[0] is None:
            return f"{place[1]:#010x}"
        known = self.tree.name(place)
        if known is not None:
            return known
        before = [at for module, at in self.tree.names if module == place[0] and place[1] - FARTHEST < at < place[1]]
        near = max(before, default=None)
        if near is None or self.tree.is_function((place[0], near)):
            return f"{place[0]}:{place[1]:#010x}"
        return f"{place[0]}:{place[1]:#010x}({self.tree.names[place[0], near]}+{place[1] - near:#x})"

    def _reach(self, access: dict[str, Any]) -> tuple[str, str]:
        offset = access["offset"] if access["offset"].startswith("-") else f"+{access['offset']}"
        steps = "".join(f"[{step:#x}*]" for step in access["steps"])
        return f"{self._base(access['base'])}{steps}", f"{offset} {_access_type(access)} {'w' if access['write'] else 'r'}"

    def _memory(self, function: Function) -> list[str]:
        found: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for access in self.game.accesses(function.place):
            base, field = self._reach(access)
            found[base][field] += 1
        rows, told = ["MEMORY"], set()
        for base, fields in found.items():
            name = base.lstrip("*").split("[")[0].split("(")[-1].split("+")[0]
            declared = self.tree.declarations.get(name)
            rows.append(f"{base}: {', '.join(f'{field}{f' x{count}' if count > 1 else ''}' for field, count in fields.items())}")
            if declared is not None and not declared.is_function and name not in told:
                told.add(name)
                rows.append(f"  {declared.path}: {declared.shown}")
        return rows if len(rows) > 1 else ["MEMORY nothing outside the stack"]

    def _instructions(self, listing: Listing) -> list[str]:
        function = listing.function
        accesses = defaultdict(list)
        for access in self.game.accesses(function.place):
            accesses[int(access["at"], 16)].append("".join(self._reach(access)))
        flow = self.game.flow(function.place)
        jumps = {int(each["address"], 16): f"{each['cases']} cases from {each['lowest']}" for each in flow["jumps"]}
        rows = ["INSTRUCTIONS, > marks the target of a branch"]
        for at in sorted(listing.reached):
            notes = [*self._note(listing, at), *accesses.get(at, ()), *([jumps[at]] if at in jumps else [])]
            text = listing.lines[at].text.replace("\t", " ")
            mark = ">" if at in listing.targets else " "
            rows.append(f"{mark}{at:08x} {text}{f'  ; {', '.join(notes)}' if notes else ''}")
            if at in listing.tables:
                rows.append(f"  their code: {' '.join(f'{target:08x}' for target in listing.tables[at])}")
        islands = [f"{each['address']} {each['size']} bytes: {each['name']}" for each in flow["unreached"]]
        return [*rows, *(["NEVER REACHED", *islands] if islands else [])]

    def _note(self, listing: Listing, at: int) -> Iterator[str]:
        line = listing.lines[at]
        if line.literal is not None and line.literal & ~3 in listing.literals:
            value = listing.literals[line.literal & ~3]
            yield f"={value:#x}{self._pointed(listing.function.module, value)}"
        elif line.target is not None and not listing.function.address <= line.target < listing.function.end:
            targets = [each for each in dict.fromkeys(listing.function.calls) if each[1] == line.target]
            yield " or ".join(self.name((module, address)) if module else "unknown overlay" for module, address in targets)

    def _pointed(self, module: str, value: int) -> str:
        for owner in dict.fromkeys(("arm9", module, "arm9-itcm")):
            name = self.tree.name((owner, value))
            if name is None and self.game.function((owner, value)) is not None:
                name = self.name((owner, value))
            if name is not None:
                return f" {name}"
        return ""

    def _called_from(self, function: Function) -> list[str]:
        certain, possible = self.callers.get(function.place, []), self.callers.get((None, function.address), [])
        rows = [f"CALLED by {self._told(certain)}"] if certain else []
        rows += [f"CALLED perhaps by {self._told(possible)}, whose overlay the map does not name"] if possible else []
        return rows or ["CALLED by nothing in the map: reached through a pointer or a table"]

    def _told(self, callers: list[Function]) -> str:
        names = ", ".join(f"{self.name(each.place)} ({shown(each.place)})" for each in callers[:MOST_CALLERS])
        more = f" and {len(callers) - MOST_CALLERS} more" if len(callers) > MOST_CALLERS else ""
        return f"{len(callers)}: {names}{more}"

    def _draft(self, function: Function) -> list[str]:
        path = self.drafts / function.module / f"{function.address:#010x}.c"
        if not path.is_file():
            return ["DRAFT none"]
        text = read_text(path).split("\n")
        body = [row.replace("  ", "\t").rstrip() for row in text if row and not row.startswith("#pragma")]
        return ["DRAFT of a decompiler, often wrong about parameters, widths and results: the instructions decide", *body]
