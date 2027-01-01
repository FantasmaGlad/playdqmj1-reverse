from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from typing import Any

from bench.case import DEVICES, FILL, FILLS, Case, Cell
from bench.errors import Unreadable
from bench.judge import Part
from bench.layout import REGISTERS
from bench.partly import Glimpses
from bench.search import Findings, Kept
from bench.storm import Trials
from bench.watch import Coverage

SIZES = (1, 2, 4)
WIDEST = 1 << 64

type Row = dict[str, Any]


def digest_of(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def _sorted(values: Iterable[Any]) -> list[Any]:
    return sorted(values, key=json.dumps)


def row_of_case(case: Case) -> Row:
    return vars(case) | {"fills": [each.hex() for each in case.fills], "storm": [[rank, cells] for rank, cells in case.storm.items()]}


def _covered_row(coverage: Coverage) -> Row:
    return {"seen": _sorted(coverage.seen), "blocks": _sorted(coverage.blocks)}


def row_of_part(part: Part) -> Row:
    found = part.findings
    row = {
        "valid": found.valid, "tried": found.tried, "work": found.work, "seconds": found.seconds,
        "is_cut_short": found.is_cut_short, "halted": found.halted, "unswept": _sorted(found.unswept), "swept": _sorted(found.swept), "found": dict(found.counts),
        "differences": [[told, row_of_case(case)] for told, case in found.differences],
        "open_buffers": _sorted(found.open_buffers), "broken": sorted(found.broken),
        "confirmed": _covered_row(part.confirmed), "glimpsed": {kind: _covered_row(each) for kind, each in part.glimpsed.kinds.items()},
        "undeclared": sorted(part.undeclared), "touched": sorted(part.touched), "cut_places": part.cut_places,
        "counts": dict(part.counts), "reasons": part.reasons,
        "early": {register: [address, row_of_case(case)] for register, (address, case) in part.early.items()},
        "moved": _sorted(part.moved),
        "strict": _sorted([*key, each.valid, each.tried, each.is_one_sided, each.is_found] for key, each in part.strict.items()),
    }
    return json.loads(json.dumps(row))


def _is(value: Any, *kinds: type) -> Any:
    if type(value) not in kinds:
        raise Unreadable(f"{type(value).__name__} where {kinds[0].__name__} is expected")
    return value


def _whole(value: Any) -> int:
    if not -WIDEST < _is(value, int) < WIDEST:
        raise Unreadable("a number of more than 64 bits")
    return value


def _count(value: Any) -> int:
    if _whole(value) < 0:
        raise Unreadable("a count below zero")
    return value


def _wholes(value: Any, count: int | None = None) -> tuple[int, ...]:
    if count is not None and len(_is(value, list)) != count:
        raise Unreadable(f"{len(value)} numbers where {count} are expected")
    return tuple(_whole(each) for each in _is(value, list))


def _texts(value: Any) -> list[str]:
    return [_is(each, str) for each in _is(value, list)]


def _counts(value: Any) -> Counter[str]:
    return Counter({name: _count(each) for name, each in _is(value, dict).items()})


def _frozen(value: Any) -> Any:
    if type(value) is list:
        return tuple(_frozen(each) for each in value)
    return _is(value, str, int, bool, type(None))


def _tuples(value: Any) -> set[tuple]:
    return {_frozen(_is(each, list)) for each in _is(value, list)}


def _cells(value: Any) -> tuple[Cell, ...]:
    cells = tuple(_wholes(each, 3) for each in _is(value, list))
    if any(address < 0 or size not in SIZES for address, _, size in cells):
        raise Unreadable("a cell that no access has")
    return cells


def case_of(value: Any) -> Case:
    row = _is(value, dict)
    fills = tuple(bytes.fromhex(each) for each in _texts(row["fills"]))
    answers = _wholes(row["answers"])
    if len(fills) != FILLS or any(len(each) != FILL for each in fills) or not answers or not 0 <= _whole(row["poison"]) < 256:
        raise Unreadable("a case that the bench does not draw")
    return Case(
        _wholes(row["registers"], REGISTERS), _wholes(row["stack"]), answers, fills, _wholes(row["devices"], DEVICES), row["poison"],
        _is(row["is_lowered"], bool), _is(row["is_long"], bool), _cells(row["memory"]),
        {_count(rank): _cells(cells) for rank, cells in _is(row["storm"], list)},
    )


def _coverage(value: Any) -> Coverage:
    row = _is(value, dict)
    return Coverage(_tuples(row["seen"]), {_wholes(each, 2) for each in _is(row["blocks"], list)})


def _told(value: Any) -> tuple[str, Case]:
    told, case = _is(value, list)
    return _is(told, str), case_of(case)


def _read_at(value: Any) -> tuple[int, Case]:
    address, case = _is(value, list)
    return _count(address), case_of(case)


def _entries(value: Any) -> set[tuple[int, int]]:
    return {(_whole(site), _whole(entry)) for site, entry in _tuples(value)}


def _trials(value: Any) -> tuple[tuple[str, int], Trials]:
    cell, site, valid, tried, is_one_sided, is_found = _is(value, list)
    return (_is(cell, str), _count(site)), Trials(_count(valid), _count(tried), _is(is_one_sided, bool), _is(is_found, bool))


def _findings(row: Row) -> Findings:
    differences = [_told(each) for each in _is(row["differences"], list)]
    buffers = {(_whole(first), _whole(second), _is(third, str)) for first, second, third in _tuples(row["open_buffers"])}
    pool: list[Kept] = []
    return Findings(
        _count(row["valid"]), _count(row["tried"]), _counts(row["found"]), pool, differences, buffers, set(_texts(row["broken"])),
        float(_is(row["seconds"], float, int)), _is(row["is_cut_short"], bool), _is(row["halted"], str), _count(row["work"]),
        _entries(row["unswept"]), _entries(row["swept"]),
    )


def part_of_row(value: Any) -> Part:
    try:
        row = _is(value, dict)
        glimpsed = Glimpses({kind: _coverage(each) for kind, each in _is(row["glimpsed"], dict).items()})
        return Part(
            _findings(row), _coverage(row["confirmed"]), set(_texts(row["undeclared"])), set(_texts(row["touched"])), _count(row["cut_places"]),
            glimpsed, _counts(row["counts"]), _texts(row["reasons"]), {name: _read_at(each) for name, each in _is(row["early"], dict).items()},
            _tuples(row["moved"]), dict(_trials(each) for each in _is(row["strict"], list)),
        )
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError) as error:
        raise Unreadable(f"not a part of a proof: {error!r}") from error
