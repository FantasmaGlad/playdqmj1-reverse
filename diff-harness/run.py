#!/usr/bin/env python3
from __future__ import annotations

import sys

UNAVAILABLE = 2
OLDEST_PYTHON = (3, 12)


def start() -> int:
    if sys.version_info < OLDEST_PYTHON:
        print("error: Python 3.12 or later is required", file=sys.stderr)
        return UNAVAILABLE
    try:
        from harness.cli import main
    except ModuleNotFoundError as error:
        if error.name != "unicorn":
            raise
        print(
            "error: unicorn is missing, run "
            "pip install --require-hashes -r diff-harness/requirements.txt",
            file=sys.stderr,
        )
        return UNAVAILABLE
    return main()


if __name__ == "__main__":
    sys.exit(start())
