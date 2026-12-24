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
        from bench.cli import main
    except ModuleNotFoundError as error:
        if error.name not in ("unicorn", "capstone"):
            raise
        print(
            f"error: {error.name} is missing, run "
            "pip install --require-hashes -r proof/requirements.txt",
            file=sys.stderr,
        )
        return UNAVAILABLE
    return main()


if __name__ == "__main__":
    sys.exit(start())
