from __future__ import annotations

import importlib.util
import os
import shutil
import unittest

COMPILER = "arm-none-eabi-gcc"
MISSING = [
    *(name for name in ("unicorn", "capstone") if importlib.util.find_spec(name) is None),
    *(name for name in (COMPILER, "make") if shutil.which(name) is None),
]


def bench_only[Case: type[unittest.TestCase]](case: Case) -> Case:
    if MISSING and "PLAYDQMJ1_ROM_EUR" in os.environ:
        raise RuntimeError(f"the rom is here and {', '.join(MISSING)} is missing: these tests cannot be skipped")
    return unittest.skipIf(MISSING, f"needs {', '.join(MISSING)}")(case)
