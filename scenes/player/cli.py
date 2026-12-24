from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from player import compare, report
from player.built import Built, open_built
from player.capture import capture
from player.cartridge import Cartridge, identify
from player.emulator import PROTOCOL, Emulator
from player.errors import Refused, Usage
from player.protocol import TEXT
from player.rules import Rules
from player.scene import Scene, load
from player.session import EPILOGUE, find_start, prepare, walk
from player.trace import LONGEST_WATCH, shown, trace

DONE, FAILED, USAGE = 0, 1, 2
PROGRAM = "python3 scenes/run.py"
MAP = Path(__file__).resolve().parents[2] / "map"
ROM, DRIVER, STARTS = "PLAYDQMJ1_ROM_EUR", "PLAYDQMJ1_SCENE_DRIVER", "PLAYDQMJ1_SCENE_STARTS"
STATES = "PLAYDQMJ1_STATES"
EPILOG = f"""environment:
  {ROM}       the ROM of the player, when --rom is not given
  {DRIVER}  the emulator driver, a program that speaks protocol {PROTOCOL}
  {STARTS}  directories of saves and states, separated by {os.pathsep!r}
  {STATES}        where capture stores a state, when --into is not given

exit status:
  0  done, and every comparison is equal
  1  a divergence, a scene that proves nothing, a refused file, a fault of the emulator
  2  wrong usage or a missing prerequisite

limits:
  Compared at each checkpoint of a scene: both screens at the same picture, then the main
  memory, the fast memories of the ARM9 and the save, at the first instant where the main
  thread waits for the next picture and nothing is being drawn or read (scenes/instants.json).
  A ROM that reaches it at another picture is told, and refused beyond two pictures.
  A ROM that rests where the original does not is told too.
  Each word that differs between the two ROMs is explained before the scene, or the ROM is
  refused. Space given up by the listed functions, and fast code past the original, belong to
  the C: a fault of the C or of its linking that has no visible effect in the scene is not
  found.
  Not compared: the sound, the memories of the ARM7 and of the screens, and whatever happens
  between two checkpoints and leaves no trace at the next.
  The ROMs are read here without dqmj1-link nor playdqmj1-core: a witness does not lean on the
  code that it judges."""


def _address(text: str) -> int:
    value = int(text, 16)
    if not text.startswith("0x") or len(text) != 10:
        raise ValueError(text)
    return value


def _patience(text: str) -> float:
    value = float(text)
    if not 0.01 <= value <= 10:
        raise ValueError(text)
    return value


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(
        prog=PROGRAM, epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Play short scenes of the game and compare the original with a built ROM.",
    )
    actions = top.add_subparsers(dest="action", required=True)
    actions.add_parser("protocol", help="describe the orders that an emulator driver answers")
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("scene", type=Path, help="a scene of scenes/library")
    shared.add_argument("--json", action="store_true", help="one JSON document on the output")
    played = argparse.ArgumentParser(add_help=False, parents=[shared])
    played.add_argument("--rom", type=Path, help="the original ROM, opened read-only")
    played.add_argument("--patience", type=_patience, default=1.0,
                        help="factor on every time limit")
    actions.add_parser("check", parents=[shared], help="read a scene, without a ROM")
    record = actions.add_parser("record", parents=[played], help="fingerprints of each checkpoint")
    record.add_argument("--pictures", type=Path,
                        help="also store each picture there, never to publish")
    pairs = ("repeat", "play the original twice"), ("compare", "play the original and a built ROM")
    for name, told in pairs:
        each = actions.add_parser(name, parents=[played], help=told)
        each.add_argument("--values", action="store_true",
                          help="show the values that differ, never to publish")
        if name == "compare":
            each.add_argument("--built", type=Path, required=True,
                              help="the built ROM, its listing beside it")
            each.add_argument("--map", type=Path, default=MAP,
                              help="the map that gives the size of each function")
    stored = actions.add_parser("capture", parents=[played],
                                help="store the memory at the end of a step")
    stored.add_argument("--name", required=True, help="name of the state")
    stored.add_argument("--after", type=int, help="frames played, all of them by default")
    stored.add_argument("--into", type=Path, help="directory of the states")
    traced = actions.add_parser("trace", parents=[played],
                                help="list the writes into a place of the memory")
    traced.add_argument("--address", type=_address, required=True, help="0x and eight digits")
    traced.add_argument("--bytes", type=int, default=4, help="size of the place")
    traced.add_argument("--values", action="store_true",
                        help="show the values written, never to publish")
    return top


class Stage:
    def __init__(self, options: argparse.Namespace) -> None:
        self.scene = load(options.scene, drafted=options.action == "record")
        rom, driver = options.rom or os.environ.get(ROM), os.environ.get(DRIVER)
        if not rom:
            raise Usage(f"no ROM, give --rom or set {ROM}")
        if not driver:
            raise Usage(f"no emulator driver, set {DRIVER}")
        self.driver, self.patience = Path(driver), options.patience
        self.original = identify(Path(rom), self.scene.rom)
        directories = [Path(one) for one in os.environ.get(STARTS, "").split(os.pathsep) if one]
        if self.scene.start.sha256 and not directories:
            raise Usage(f"the scene starts from a file, set {STARTS}")
        self.start = find_start(self.scene, directories)

    def emulator(self, name: str) -> Emulator:
        return Emulator(self.driver, name, self.patience)

    def prepare(self, emulator: Emulator, built: Built | None = None) -> None:
        prepare(emulator, self.original, self.scene, self.start, built)


def _print(told: object) -> None:
    print(json.dumps(told, indent=2))


def _settle(told: dict[str, object], options: argparse.Namespace) -> int:
    if options.json:
        _print(told)
    else:
        print("\n".join(report.lines(told)))
    return DONE if report.succeeded(told) else FAILED


def _protocol(_options: argparse.Namespace) -> int:
    print(TEXT, end="")
    return DONE


def _check(options: argparse.Namespace) -> int:
    scene = load(options.scene)
    told = {"scene": scene.name, "start": scene.start.kind, "frames": scene.frames,
            "checkpoints": scene.checkpoints, "exclusions": len(scene.exclusions)}
    if options.json:
        _print(told)
    else:
        print(" ".join(f"{name}={value}" for name, value in told.items()))
    return DONE


def _pair(options: argparse.Namespace, built_path: Path | None) -> int:
    stage = Stage(options)
    built = open_built(built_path, stage.original, options.map) if built_path else None
    rules = Rules(stage.original, stage.scene, built)
    other = built.cartridge if built else stage.original
    with stage.emulator("original") as one, stage.emulator("built" if built else "again") as two:
        stage.prepare(one)
        stage.prepare(two, built)
        result = compare.play(stage.scene, rules, (one, two), (stage.original, other))
        if built:
            compare.count_passages(result, built, two)
    return _settle(report.compared(result, rules, built, options.values), options)


def _store_picture(directory: Path, index: int, picture: bytes) -> None:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{index:04d}.ppm").write_bytes(b"P6 256 384 255\n" + picture)
    except OSError as error:
        raise Refused(f"{directory}: cannot be written: {error}") from error


def _record(options: argparse.Namespace) -> int:
    stage = Stage(options)
    told = []
    with stage.emulator("original") as emulator:
        stage.prepare(emulator)
        steps = *stage.scene.steps, EPILOGUE
        for found in walk(stage.scene, [emulator], [stage.original], steps):
            for one in found:
                told.append(report.recorded(stage.scene, one))
                if options.pictures:
                    _store_picture(options.pictures, one.index, one.picture)
    if not told:
        raise Refused(f"{stage.scene.name}: the scene records nothing")
    if options.json:
        _print({"schema": report.SCHEMA, "scene": stage.scene.name, "checkpoints": told})
    else:
        for one in told:
            memory = " ".join(f"{name}={value[:12]}" for name, value in one["memory"].items())
            print(f"{one['checkpoint']} frame={one['frame']} {one['instant']}+{one['waited']} "
                  f"modules={','.join(one['modules'])} "
                  f"picture={one['picture'][:12]} {memory}")
    return DONE


def _capture(options: argparse.Namespace) -> int:
    into = options.into or os.environ.get(STATES)
    if not into:
        raise Usage(f"no directory of states, give --into or set {STATES}")
    stage = Stage(options)
    with stage.emulator("original") as emulator:
        stage.prepare(emulator)
        after = stage.scene.frames if options.after is None else options.after
        target = Path(into), options.name
        modules = capture(stage.scene, emulator, stage.original, target, after)
    told = {"scene": stage.scene.name, "state": options.name, "modules": list(modules)}
    if options.json:
        _print(told)
    else:
        print(f"{options.name} modules={','.join(modules)}")
    return DONE


def _trace(options: argparse.Namespace) -> int:
    if not 1 <= options.bytes <= LONGEST_WATCH:
        raise Usage(f"--bytes goes from 1 to {LONGEST_WATCH}")
    stage = Stage(options)
    writes, dropped = [], 0
    with stage.emulator("original") as emulator:
        stage.prepare(emulator)
        place = options.address, options.bytes
        for found, lost in trace(stage.scene, emulator, stage.original, *place):
            writes += [shown(one, options.values) for one in found]
            dropped += lost
    if options.json:
        _print({"schema": report.SCHEMA, "scene": stage.scene.name,
                "dropped": dropped, "writes": writes})
    else:
        for one in writes:
            print(" ".join(f"{name}={value}" for name, value in one.items()))
        print(f"writes={len(writes)} dropped={dropped}")
    return FAILED if dropped else DONE


def main(arguments: Sequence[str] | None = None) -> int:
    options = parser().parse_args(arguments)
    actions = {
        "protocol": _protocol, "check": _check, "record": _record, "capture": _capture,
        "trace": _trace,
        "repeat": lambda chosen: _pair(chosen, None),
        "compare": lambda chosen: _pair(chosen, chosen.built),
    }
    try:
        return actions[options.action](options)
    except Usage as error:
        print(f"error: {error}", file=sys.stderr)
        return USAGE
    except Refused as error:
        print(f"error: {error}", file=sys.stderr)
        return FAILED
