#!/usr/bin/env python3
from __future__ import annotations

import signal
import sys

UNAVAILABLE = 2
OLDEST_PYTHON = (3, 12)
TERMINATED = 128 + signal.SIGTERM


def start() -> int:
    if sys.version_info < OLDEST_PYTHON:
        print("error: Python 3.12 or later is required", file=sys.stderr)
        return UNAVAILABLE
    from batching.cli import main

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(TERMINATED))
    return main()


if __name__ == "__main__":
    sys.exit(start())
