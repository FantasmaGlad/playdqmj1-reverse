from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from player.document import Node, distinct, open_document
from player.exclusion import Exclusion, load_exclusions
from player.memory import MODULES, PLACES, Span, span

SCHEMA = 1
KEYS = ("a", "b", "select", "start", "right", "left", "up", "down", "r", "l", "x", "y")
LARGEST_SCENE = 256 << 10
EXCLUSIONS = Path(__file__).resolve().parents[1] / "exclusions.json"
STARTS = ("boot", "save", "state")
MOST_STEPS, MOST_REPEATS, MOST_FRAMES, MOST_CHECKPOINTS = 2_000, 1_000, 36_000, 1_000
LONGEST_STEP = 3_600
MOST_ENTRIES = 256
LARGEST_OBJECT = 64 << 10


@dataclass(frozen=True)
class Step:
    press: tuple[str, ...]
    touch: tuple[int, int] | None
    frames: int
    record: bool


@dataclass(frozen=True)
class Start:
    kind: str
    sha256: str | None


@dataclass(frozen=True)
class Named:
    name: str
    span: Span


@dataclass(frozen=True)
class Scene:
    name: str
    rom: str
    start: Start
    steps: tuple[Step, ...]
    objects: tuple[Named, ...]
    reaches: tuple[tuple[str, int], ...]
    exclusions: tuple[Exclusion, ...]
    expected: tuple[str, ...]

    @property
    def frames(self) -> int:
        return sum(step.frames for step in self.steps)

    @property
    def checkpoints(self) -> int:
        return sum(step.record for step in self.steps)


def _touch(node: Node) -> tuple[int, int]:
    x, y = node.items(2, 2)
    return x.integer(0, 255), y.integer(0, 191)


def _step(fields: dict[str, Node]) -> Step:
    press = ()
    if "press" in fields:
        press = tuple(key.one_of(KEYS) for key in fields["press"].items(1, len(KEYS)))
        if len(set(press)) != len(press):
            raise fields["press"].refuse("a key is named twice")
    touch = _touch(fields["touch"]) if "touch" in fields else None
    record = "record" in fields and fields["record"].boolean()
    return Step(press, touch, fields["frames"].integer(1, LONGEST_STEP), record)


def _single(node: Node) -> Step:
    return _step(node.table({"frames"}, {"press", "touch", "record"}))


def _expanded(node: Node) -> Iterator[Step]:
    for item in node.items(0, MOST_STEPS):
        if isinstance(item.value, dict) and "repeat" in item.value:
            fields = item.table({"repeat", "steps"})
            block = [_single(one) for one in fields["steps"].items(1, MOST_STEPS)]
            for _ in range(fields["repeat"].integer(1, MOST_REPEATS)):
                yield from block
        else:
            yield _single(item)


def _steps(node: Node) -> tuple[Step, ...]:
    steps, frames, checkpoints = [], 0, 0
    for step in _expanded(node):
        steps.append(step)
        frames += step.frames
        checkpoints += step.record
        if frames > MOST_FRAMES or checkpoints > MOST_CHECKPOINTS:
            raise node.refuse(f"more than {MOST_FRAMES} frames or {MOST_CHECKPOINTS} checkpoints")
    return tuple(steps)


def _start(node: Node) -> Start:
    fields = node.table({"kind"}, {"sha256"})
    kind = fields["kind"].one_of(STARTS)
    if (kind == "boot") == ("sha256" in fields):
        raise node.refuse("a save or a state has a sha256, a boot has none")
    return Start(kind, fields["sha256"].sha256() if "sha256" in fields else None)


def _object(node: Node) -> Named:
    fields = node.table({"name", "module", "address", "bytes"})
    size = fields["bytes"].integer(1, LARGEST_OBJECT)
    where = span(fields["module"].one_of(PLACES), fields["address"].address(), size, node.where)
    return Named(fields["name"].name(), where)


def _chosen(node: Node, known: dict[str, Exclusion]) -> tuple[Exclusion, ...]:
    names = [one.one_of(tuple(known)) for one in node.items(0, MOST_ENTRIES)]
    distinct(node, names)
    return tuple(known[name] for name in names)


def _reached(node: Node) -> tuple[str, int]:
    fields = node.table({"module", "address"})
    return fields["module"].one_of(MODULES), fields["address"].address()


def _scene(node: Node, known: dict[str, Exclusion]) -> Scene:
    fields = node.table({
        "schema", "name", "rom", "start", "steps", "objects", "reaches", "exclusions",
        "expected",
    })
    fields["schema"].integer(SCHEMA, SCHEMA)
    objects = tuple(_object(one) for one in fields["objects"].items(0, MOST_ENTRIES))
    distinct(fields["objects"], [one.name for one in objects])
    reaches = tuple(_reached(one) for one in fields["reaches"].items(0, MOST_ENTRIES))
    distinct(fields["reaches"], list(reaches))
    return Scene(
        fields["name"].name(), fields["rom"].sha256(),
        _start(fields["start"]), _steps(fields["steps"]), objects, reaches,
        _chosen(fields["exclusions"], known),
        tuple(one.sha256() for one in fields["expected"].items(0, MOST_CHECKPOINTS)),
    )


def load(path: Path, exclusions: Path = EXCLUSIONS, drafted: bool = False) -> Scene:
    known = load_exclusions(exclusions)
    scene = open_document(path, LARGEST_SCENE, lambda node: _scene(node, known))
    if len(scene.expected) != scene.checkpoints and not drafted:
        reason = f"{scene.checkpoints} checkpoints, {len(scene.expected)} expected fingerprints"
        raise Node(None, str(path)).refuse(f"{reason}, take those of the action record")
    if drafted:
        scene = replace(scene, expected=())
    if path.name != f"{scene.name}.json":
        raise Node(None, str(path)).refuse(f"the scene is named {scene.name}, not its file")
    return scene
