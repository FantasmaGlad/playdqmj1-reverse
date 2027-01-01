from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable

from bench.gamemap import Place
from bench.layout import Layout
from bench.program import Closure
from bench.types import shown
from bench.workbench import Bench

RULES = 9


def _layout(layout: Layout) -> list:
    return [shown(layout.result), [shown(word) for word in layout.words], *(["variadic"] if layout.is_variadic else ()), *([layout.given.row] if layout.given is not None else ())]


def _common(bench: Bench, closure: Closure) -> list[str]:
    todo = sorted(name for name in closure.targets if name in bench.program.common)
    found: dict[str, str] = {}
    while todo:
        name = todo.pop()
        if name not in found:
            inner = bench.program.common[name].closure(name)
            found[name] = inner.fingerprint
            todo.extend(each for each in inner.targets if each in bench.program.common)
    return sorted(found.values())


def key_of(bench: Bench, name: str, touched: Iterable[str] = ()) -> str:
    unit = bench.program.unit(name)
    closure = unit.closure(name)
    function = bench.game.function(bench.symbols.by_name[name].place)
    if function is None:
        raise unit.fail(f"{name} is not a function of the map")
    called: dict[Place, list] = {}
    for target in closure.targets | {name}:
        known = bench.symbols.by_name.get(target)
        if known is not None and known.is_function:
            if target not in unit.types.prototypes:
                raise unit.fail(f"{target} is used without a prototype")
            called[known.place] = _layout(bench.bounds.layout(target, unit.types.prototypes[target]))
    parts = {
        "rules": RULES,
        "object": closure.fingerprint,
        "common": _common(bench, closure),
        "original": [function.module, function.address, function.signature],
        "prototypes": [[*place, layout] for place, layout in sorted(called.items())],
        "bounds": bench.bounds.touching(name, function.reads | function.writes, touched),
    }
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()
