from __future__ import annotations

import os
import shutil
import unittest

TOOLS = ("arm-none-eabi-gcc", "arm-none-eabi-nm", "arm-none-eabi-objdump", "make")
REQUIRED_BY = ("CI", "PLAYDQMJ1_ROM_EUR")
MISSING = [name for name in TOOLS if shutil.which(name) is None]


def tools_only[Case: type[unittest.TestCase]](case: Case) -> Case:
    required = [name for name in REQUIRED_BY if name in os.environ]
    if MISSING and required:
        raise RuntimeError(f"{required[0]} is set and {', '.join(MISSING)} is missing: these tests cannot be skipped")
    return unittest.skipIf(MISSING, f"needs {', '.join(MISSING)}")(case)
