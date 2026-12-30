from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from player import compare, report, suite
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
  A picture is lost when a turn of the main loop takes a refresh of the screens more than the
  game wants (scenes/pace.json). The turns of the two ROMs are compared one by one: a ROM that
  loses more of them in a turn than the original in the same turn is refused, whatever it gains
  elsewhere. So is a ROM that ends another number of turns or whose turn wants another number of
  pictures. The margin is what is left before the refresh that the loop waits for, once its work
  is done: it is told, with the turn that gives up most of it, and refuses nothing. Both are
  those of the emulator, not of a console.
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


def _add_players(to: argparse.ArgumentParser) -> None:
    to.add_argument("--rom", type=Path, help="the original ROM, opened read-only")
    to.add_argument("--patience", type=_patience, default=1.0, help="factor on every time limit")


def _add_built(to: argparse.ArgumentParser) -> None:
    to.add_argument("--built", type=Path, required=True,
                    help="the built ROM, its listing beside it")
    to.add_argument("--map", type=Path, default=MAP,
                    help="the map that gives the size of each function")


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
    _add_players(played)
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
            _add_built(each)
    several = actions.add_parser("suite", help="compare several scenes, or a share of them")
    several.add_argument("scenes", type=Path, nargs="+", help="scenes of scenes/library")
    several.add_argument("--share", type=suite.share, default=(1, 1), metavar="K/N",
                         help="the scenes of part K of N, of about the same length")
    several.add_argument("--json", action="store_true", help="one JSON document on the output")
    several.add_argument("--values", action="store_true",
                         help="show the values that differ, never to publish")
    _add_players(several)
    _add_built(several)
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
    def __init__(self, options: argparse.Namespace, scene: Path) -> None:
        self.scene = load(scene, drafted=options.action == "record")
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


def _played(
    options: argparse.Namespace, scene: Path, built_path: Path | None
) -> dict[str, object]:
    stage = Stage(options, scene)
    built = open_built(built_path, stage.original, options.map) if built_path else None
    rules = Rules(stage.original, stage.scene, built)
    other = built.cartridge if built else stage.original
    with stage.emulator("original") as one, stage.emulator("built" if built else "again") as two:
        stage.prepare(one)
        stage.prepare(two, built)
        result = compare.play(stage.scene, rules, (one, two), (stage.original, other))
        if built:
            compare.count_passages(result, built, two)
    return report.compared(result, rules, built, options.values)


def _pair(options: argparse.Namespace, built_path: Path | None) -> int:
    return _settle(_played(options, options.scene, built_path), options)


def _suite(options: argparse.Namespace) -> int:
    chosen, told, refused = suite.shared(options.scenes, *options.share), [], 0
    if not chosen:
        raise Usage("this share holds no scene")
    for path in chosen:
        started = time.monotonic()
        try:
            one = _played(options, path, options.built)
        except Refused as error:
            refused += 1
            print(f"error: {path.stem}: {error}", file=sys.stderr)
            continue
        told.append(one | {"seconds": round(time.monotonic() - started, 1)})
        if not options.json:
            print("\n".join([*report.lines(one), f"  seconds={told[-1]['seconds']}"]), flush=True)
    equal = sum(report.succeeded(one) for one in told)
    if options.json:
        _print({"schema": report.SCHEMA, "scenes": told, "refused": refused})
    else:
        print(f"scenes={len(chosen)} equal={equal} refused={refused}")
    return DONE if equal == len(chosen) else FAILED


def _store_picture(directory: Path, index: int, picture: bytes) -> None:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / f"{index:04d}.ppm").write_bytes(b"P6 256 384 255\n" + picture)
    except OSError as error:
        raise Refused(f"{directory}: cannot be written: {error}") from error


def _record(options: argparse.Namespace) -> int:
    stage = Stage(options, options.scene)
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
    stage = Stage(options, options.scene)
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
    stage = Stage(options, options.scene)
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
        "trace": _trace, "suite": _suite,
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
