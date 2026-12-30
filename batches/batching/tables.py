from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from batching.cut import FEWEST_BYTES, Batch, Cut
from batching.folder import Missing, Page
from batching.gamemap import MODULES, Place, shown
from batching.order import late_models
from batching.scope import Scope
from batching.status import RANKS, Status


def _rows(columns: Sequence[str], rows: Iterable[Sequence[Any]]) -> list[str]:
    texts = [list(columns), *([str(cell) for cell in row] for row in rows)]
    widths = [max(len(row[rank]) for row in texts) for rank in range(len(columns))]
    return ["  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip() for row in texts]


def _totals(batches: Iterable[Batch]) -> dict[str, int]:
    found = list(batches)
    return {
        "batches": len(found),
        "functions": sum(len(each.functions) for each in found),
        "bytes": sum(each.size for each in found),
        "distinct": sum(each.distinct for each in found),
        "alone": sum(len(each.functions) == 1 for each in found),
        "short": sum(len(each.functions) > 1 and each.distinct < FEWEST_BYTES for each in found),
    }


def _by_module(ranked: Sequence[Batch]) -> dict[str, dict[str, int]]:
    named = {each.name: {function.module for function in each.functions} for each in ranked}
    rows = {module: [each for each in ranked if named[each.name] == {module} and each.name.startswith(module)] for module in MODULES}
    rows["pilot"] = [each for each in ranked if each.name == "pilot"]
    return {module: _totals(found) for module, found in rows.items() if found} | {"total": _totals(ranked)}


def left_out_rows(scope: Scope) -> list[dict[str, Any]]:
    rows = []
    for module in MODULES:
        found = [each for each in scope.left_out if each.function.module == module]
        called = [{**_place(each.function.place), "callers": [_place(place) for place in each.callers]} for each in found if each.callers]
        if found:
            size = sum(each.function.size for each in found)
            rows.append({"module": module, "functions": len(found), "bytes": size, "called": called})
    return rows


def left_out_lines(scope: Scope) -> list[str]:
    lines = []
    for row in left_out_rows(scope):
        counts = f"{row['functions']} functions, {row['bytes']} bytes, {len(row['called'])} called from the batches"
        lines.append(f"without origin, left out of {row['module']}: {counts}")
        for each in row["called"]:
            callers = ", ".join(f"{caller['module']} {caller['address']}" for caller in each["callers"])
            lines.append(f"  {each['module']} {each['address']}, called by {callers}")
    return lines


def plan_document(cut: Cut, ranked: Sequence[Batch], order: str, digests: dict[str, str]) -> dict[str, Any]:
    late, batches = late_models(cut, list(ranked)), []
    for rank, batch in enumerate(ranked):
        functions = []
        for place in batch.places:
            row: dict[str, Any] = {"module": place[0], "address": f"{place[1]:#010x}"}
            if place in cut.models:
                module, address = cut.models[place]
                row["repeats"] = {"module": module, "address": f"{address:#010x}"}
            if place in cut.scope.doubtful:
                row["doubtful"] = True
            functions.append(row)
        batches.append({
            "rank": rank, "name": batch.name, "bytes": batch.size, "distinct": batch.distinct, "top": batch.top,
            "level": round(batch.level, 1), "callers": batch.callers, "models_later": late[batch.name], "functions": functions,
        })
    unnamed = [{"module": place[0], "address": f"{place[1]:#010x}", "target": f"{at:#010x}"} for place, at in cut.scope.unnamed_calls]
    return {
        "schema": 1, "order": order, "map": digests, "totals": _by_module(ranked), "calls_of_unknown_overlay": unnamed,
        "without_origin": left_out_rows(cut.scope), "batches": batches,
    }


def plan_table(cut: Cut, ranked: Sequence[Batch]) -> list[str]:
    late = late_models(cut, list(ranked))
    columns = ("rank", "batch", "last", "functions", "bytes", "distinct", "top", "level", "callers", "models later")
    rows = []
    for rank, each in enumerate(ranked):
        last = f"{each.functions[-1].address:#010x}"
        numbers = (len(each.functions), each.size, each.distinct, each.top, f"{each.level:.1f}", each.callers)
        rows.append((rank, each.name, last, *numbers, " ".join(late[each.name])))
    names = ("batches", "functions", "bytes", "distinct", "alone", "short")
    totals = ((module, *(count[name] for name in names)) for module, count in _by_module(ranked).items())
    lines = [*_rows(columns, rows), "", *_rows(("module", *names), totals), ""]
    for each in ranked:
        doubtful = [shown(place) for place in each.places if place in cut.scope.doubtful]
        if doubtful:
            lines.append(f"doubtful in {each.name}: {', '.join(doubtful)}")
    for place, target in cut.scope.unnamed_calls:
        lines.append(f"{shown(place)} calls {target:#010x} in an overlay that the map does not name")
    return lines + left_out_lines(cut.scope)


def pages_table(pages: Sequence[Page]) -> list[str]:
    rows = _rows(("bytes", "lines", "page"), ((page.size, page.lines, page.path) for page in pages))
    return [*rows, f"total: {len(pages)} pages, {sum(page.size for page in pages)} bytes"]


def _place(place: Place | None) -> dict[str, str]:
    return {} if place is None else {"module": place[0], "address": f"{place[1]:#010x}"}


def missing_rows(missing: Sequence[Missing]) -> list[dict[str, Any]]:
    return [{**_place(each.place), "name": each.name, "cause": each.cause, "reasons": list(each.reasons)} for each in missing]


def status_document(status: Status) -> dict[str, Any]:
    return {
        "schema": 1,
        "modules": {name: dict(count) for name, count in status.modules.items()},
        "subsystems": {name: dict(count) for name, count in status.subsystems.items()},
        "batches": status.batches,
        "held": [{**_place(place), "name": status.names[place], "cause": cause} for place, cause in status.held],
        "unreached": [{**_place(place), "name": status.names[place]} for place in status.unreached],
        "without_origin": left_out_rows(status.scope),
        "refused": status.refused,
    }


def status_table(status: Status) -> list[str]:
    lines = []
    for title, counts in (("module", status.modules), ("subsystem", status.subsystems)):
        rows = ((name, count["functions"], count["bytes"], *(count[rank] for rank in RANKS)) for name, count in counts.items())
        lines += [*_rows((title, "functions", "bytes", *RANKS), rows), ""]
    moved = [row for row in status.batches if row["state"] != "free"]
    rows = ((row["name"], row["state"], row["folder"] or "", row["functions"], *(row.get(rank, 0) for rank in RANKS)) for row in moved)
    lines += [*_rows(("batch", "state", "folder", "functions", *RANKS), rows), f"{len(status.batches) - len(moved)} batches are free", ""]
    lines += [f"held: {shown(place)} {status.names[place]}: {cause}" for place, cause in status.held]
    lines += [f"unreached: {shown(place)} {status.names[place]}: no scene passes through it" for place in status.unreached]
    lines += left_out_lines(status.scope)
    return lines + [f"error: {each}" for each in status.refused]
