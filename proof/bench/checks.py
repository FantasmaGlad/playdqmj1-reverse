from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from bench.gamemap import Function
from bench.layout import lay_out, rank_of
from bench.results import Results
from bench.types import RUNTIME, Kind, Prototype
from bench.workbench import Bench

RANGES = {
    "bool": (0, 1), "u8": (0, 255), "s8": (-128, 127), "u16": (0, 65535), "s16": (-32768, 32767),
    "word": (-(1 << 31), (1 << 32) - 1),
}
WHOLE = (1 << 32) - 1


@dataclass(frozen=True)
class Remark:
    kind: str
    name: str
    text: str
    is_refusal: bool

    def __str__(self) -> str:
        return f"{self.kind} {self.name}: {self.text}"


def used_by(bench: Bench, names: list[str]) -> dict[str, Prototype]:
    found: dict[str, Prototype] = {}
    for name in names:
        unit = bench.program.unit(name)
        wanted = {name, *(target for target in unit.closure(name).targets if _is_function(bench, target))}
        for each in sorted(wanted):
            if each in unit.types.prototypes:
                found.setdefault(each, unit.types.prototypes[each])
            elif each not in bench.program.common:
                raise unit.fail(f"{each} is used without a prototype")
    return found


def _is_function(bench: Bench, name: str) -> bool:
    known = bench.symbols.by_name.get(name)
    return known is not None and known.is_function


def remarks_on(bench: Bench, names: list[str]) -> Iterator[Remark]:
    for name, prototype in sorted(used_by(bench, names).items()):
        function = bench.game.function(bench.symbols.by_name[name].place)
        if function is not None and name not in RUNTIME:
            bench.bounds.layout(name, prototype)
            yield from _arguments(name, function, prototype)
            yield from _unusual(bench, name, function)
            yield from _result(bench, name, function, prototype)
            yield from _buffers(bench, name, function, prototype)
    yield from _unknown_parameters(bench)


def _arguments(name: str, function: Function, prototype: Prototype) -> Iterator[Remark]:
    declared, read = len(lay_out(prototype).words), function.flow.words
    if declared < read:
        yield Remark("PROTOTYPE", name, f"{declared} words of arguments declared, {read} read", True)
    for argument, reason in function.flow.uncertain:
        if rank_of(argument) >= declared and not prototype.is_variadic:
            yield Remark("UNCERTAIN", name, f"{argument} may be read ({reason}) and is not declared", False)


def _unusual(bench: Bench, name: str, function: Function) -> Iterator[Remark]:
    if not function.flow.unusual:
        return
    excused = [each for each in function.flow.unusual if each in bench.bounds.unset.get(name, ())]
    if excused:
        yield Remark("UNSET", name, f"{', '.join(excused)} read before being written, as rom/eur/justified.txt says", False)
    left = [each for each in function.flow.unusual if each not in excused]
    if not left:
        return
    registers, cases = ", ".join(left), Results(bench).cleared(name)
    if cases:
        yield Remark("CLEARED", name, f"{registers} looks read before being written, none of {cases} cases reads it so", False)
    else:
        yield Remark("PROTOTYPE", name, f"{registers} read before being written, which no prototype says", True)


def _result(bench: Bench, name: str, function: Function, prototype: Prototype) -> Iterator[Remark]:
    result, flow = prototype.result, function.flow
    is_refusal = name not in bench.bounds.justified
    if result.form == "void":
        if flow.result_read != "no":
            how = "a caller reads r0" if flow.result_read == "yes" else "it is reached through a pointer"
            yield Remark("RESULT", name, f"declared void, {how}", is_refusal)
    elif result.form == "integer" and result.high - result.low < WHOLE:
        wide = sorted({left for left in flow.result if not _fits(left, result, prototype)})
        if wide:
            yield Remark("RESULT", name, f"declared {result.low} to {result.high}, the original leaves {', '.join(wide)}", is_refusal)
    if result.form != "wide" and flow.high_read == "yes":
        yield Remark("RESULT", name, "a caller reads r1 and the result is not of 64 bits", is_refusal)


def _buffers(bench: Bench, name: str, function: Function, prototype: Prototype) -> Iterator[Remark]:
    ranks = lay_out(prototype).ranks
    for (owner, rank), size in sorted(bench.bounds.buffers.items()):
        reached = bench.game.reach(function, ranks.index(rank)).bytes if owner == name else 0
        if reached > size:
            yield Remark("BUFFER", name, f"{size} bytes given to the parameter {rank}, the original reaches {reached}", True)


def _fits(left: str, result: Kind, prototype: Prototype) -> bool:
    if left in RANGES:
        low, high = RANGES[left]
        return result.low <= low and high <= result.high
    words, rank = lay_out(prototype).words, int(left[1:])
    if rank >= len(words) or words[rank].form != "integer":
        return False
    return result.low <= words[rank].low and words[rank].high <= result.high


def _unknown_parameters(bench: Bench) -> Iterator[Remark]:
    wanted = set(bench.bounds.parameters)
    if not wanted:
        return
    for unit in {id(unit): unit for unit in bench.program.units.values()}.values():
        for prototype in unit.types.prototypes.values():
            wanted -= set(prototype.names)
    for name in sorted(wanted):
        yield Remark("RANGE", name, "no function has a parameter of this name", True)
