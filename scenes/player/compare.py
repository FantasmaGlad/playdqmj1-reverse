from __future__ import annotations

import hashlib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from player.built import Built
from player.cartridge import Cartridge
from player.emulator import Emulator
from player.function import Function
from player.pace import Behind, Pace, behind, load_pace, unpaired
from player.rules import Finding, Rules
from player.scene import Scene
from player.session import EPILOGUE, Checkpoint, live_objects, read_word, walk
from player.trace import watch, written_by_arm9

MOST_LATE = 2
EQUAL, DIVERGES, SLOWER, MUTE = "equal", "DIVERGES", "SLOWER", "MUTE"
UNPAIRED = "UNPAIRED"


@dataclass
class Comparison:
    scene: Scene
    checkpoints: int = 0
    diverging: list[tuple[int, int, list[Finding]]] = field(default_factory=list)
    pictures: set[bytes] = field(default_factory=set)
    modules: set[str] = field(default_factory=set)
    passages: dict[Function, int | None] = field(default_factory=dict)
    mute: list[str] = field(default_factory=list)
    kinds: Counter[str] = field(default_factory=Counter)
    late: list[int] = field(default_factory=list)
    rested_alone: int = 0
    paces: tuple[Pace, Pace] = field(default_factory=lambda: (Pace(), Pace()))

    @property
    def verdict(self) -> str:
        if self.diverging:
            return DIVERGES
        if self.behind:
            return SLOWER
        if self.unpaired:
            return UNPAIRED
        return MUTE if self.mute else EQUAL

    @property
    def behind(self) -> Behind | None:
        return behind(*self.paces)

    @property
    def unpaired(self) -> list[str]:
        return unpaired(*self.paces)


def _objects(scene: Scene, left: Checkpoint, right: Checkpoint) -> list[Finding]:
    findings = []
    for one in live_objects(scene, left.modules):
        mine, other = one.span.cut(left.memory), one.span.cut(right.memory)
        if mine != other:
            findings.append(Finding(one.name, sum(x != y for x, y in zip(mine, other))))
    return findings


def judge(scene: Scene, rules: Rules, left: Checkpoint, right: Checkpoint) -> list[Finding]:
    findings = []
    if left.picture != right.picture:
        wrong = sum(x != y for x, y in zip(left.picture, right.picture))
        findings.append(Finding("picture", wrong))
    if right.waited is None:
        return [*findings, Finding(f"no {left.kind} in the next pictures, in checkpoints", 1)]
    late = abs(right.waited - left.waited)
    if late > MOST_LATE:
        findings.append(Finding(f"{left.kind} reached at another picture, in pictures", late))
    if left.modules != right.modules:
        findings.append(Finding(f"modules loaded, {left.modules} and {right.modules}", 1))
    return findings + _objects(scene, left, right) + rules.memory(left, right)


def _follow(paces: Sequence[Pace], pair: Sequence[Emulator], since: int) -> int:
    for pace, emulator in zip(paces, pair):
        pace.add(*emulator.turns(since))
    return pair[0].frame


def _watch_sound(rules: Rules, pair: Sequence[Emulator]) -> None:
    for emulator in pair:
        if rules.watched:
            watch(emulator, rules.watched.span.address, rules.watched.span.size)


def _look_at_sound(rules: Rules, pair: Sequence[Emulator]) -> None:
    for emulator in pair:
        if rules.watched and not rules.written:
            told = written_by_arm9(emulator)
            rules.written = told and f"{emulator.name}: {told}"


def play(
    scene: Scene, rules: Rules, pair: Sequence[Emulator], cartridges: Sequence[Cartridge]
) -> Comparison:
    result, order = Comparison(scene), load_pace().order()
    for emulator in pair:
        emulator.ask(order)
    _watch_sound(rules, pair)
    seen = pair[0].frame
    for found in walk(scene, pair, cartridges, (*scene.steps, EPILOGUE)):
        seen = _follow(result.paces, pair, seen)
        _look_at_sound(rules, pair)
        if not found:
            continue
        left, right = found
        result.checkpoints += 1
        result.pictures.add(hashlib.sha256(left.picture).digest())
        result.modules.update(left.modules)
        result.kinds[left.kind] += 1
        if right.waited not in (None, left.waited):
            result.late.append(right.waited - left.waited)
        result.rested_alone += right.waited is not None and right.rested and not left.rested
        findings = judge(scene, rules, left, right)
        if findings:
            result.diverging.append((left.index, left.frame, findings))
    if not all(one.turns for one in result.paces):
        result.mute.append("the main loop of the game never ended a turn")
    if not scene.steps or not scene.steps[-1].record:
        result.mute.append("the scene does not record its last frame")
    live = live_objects(scene, result.modules)
    result.mute += [f"{one.name} was never in memory" for one in scene.objects if one not in live]
    return result


def count_passages(result: Comparison, built: Built, emulator: Emulator) -> None:
    for one in (one for one in built.functions if one.written):
        result.passages[one] = None if one.counter is None else read_word(emulator, one.counter)
    if not any(result.passages.values()):
        result.mute.append("no counter of a written function has moved")
    counted = {(one.module, one.address): count for one, count in result.passages.items()}
    for module, address in result.scene.reaches:
        if (module, address) in counted and not counted[module, address]:
            where = f"{module} {address:#010x}"
            result.mute.append(f"{where} is placed and its counter says no passage")
