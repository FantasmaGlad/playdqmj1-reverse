#!/usr/bin/env python3
from __future__ import annotations

import sys

USAGE = 2
OLDEST_PYTHON = (3, 12)


def start() -> int:
    if sys.version_info < OLDEST_PYTHON:
        print("error: Python 3.12 or later is required", file=sys.stderr)
        return USAGE
    from player.cli import main

    return main()


if __name__ == "__main__":
    sys.exit(start())
