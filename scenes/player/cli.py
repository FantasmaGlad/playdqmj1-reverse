from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from player.errors import Refused
from player.scene import load

DONE, FAILED = 0, 1
PROGRAM = "python3 scenes/run.py"
EPILOG = """exit status:
  0  done
  1  a refused file
  2  wrong usage or a missing prerequisite"""


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(
        prog=PROGRAM, epilog=EPILOG, formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Read the short scenes of the game that a built ROM is judged on.",
    )
    actions = top.add_subparsers(dest="action", required=True)
    shared = argparse.ArgumentParser(add_help=False)
    shared.add_argument("scene", type=Path, help="a scene of scenes/library")
    shared.add_argument("--json", action="store_true", help="one JSON document on the output")
    actions.add_parser("check", parents=[shared], help="read a scene, without a ROM")
    return top


def _print(told: object) -> None:
    print(json.dumps(told, indent=2))


def _check(options: argparse.Namespace) -> int:
    scene = load(options.scene)
    told = {"scene": scene.name, "start": scene.start.kind, "frames": scene.frames,
            "checkpoints": scene.checkpoints, "exclusions": len(scene.exclusions)}
    if options.json:
        _print(told)
    else:
        print(" ".join(f"{name}={value}" for name, value in told.items()))
    return DONE


def main(arguments: Sequence[str] | None = None) -> int:
    options = parser().parse_args(arguments)
    try:
        return _check(options)
    except Refused as error:
        print(f"error: {error}", file=sys.stderr)
        return FAILED
