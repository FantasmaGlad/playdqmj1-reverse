#!/usr/bin/env python3
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


def detect_emulators() -> dict[str, str | None]:
    return {
        "desmume-cli": shutil.which("desmume-cli"),
        "melonDS": shutil.which("melonDS"),
    }


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: diff_emulator.py <rom.nds> [--smoke]", file=sys.stderr)
        return 2
    rom_path = Path(sys.argv[1]).resolve()
    if not rom_path.is_file():
        print(f"error: missing rom {rom_path}", file=sys.stderr)
        return 1
    found = detect_emulators()
    for name, path in found.items():
        print(f"emulator.{name}={path or 'ABSENT'}")
    if "--smoke" not in sys.argv:
        return 0
    desmume = found.get("desmume-cli")
    if not desmume:
        print("emulator.smoke=SKIPPED (desmume-cli absent)")
        return 0
    proc = subprocess.run(
        [desmume, "--help"],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    output = f"{proc.stdout}\n{proc.stderr}"
    if "DeSmuME" not in output:
        print(f"emulator.smoke=ERROR (rc={proc.returncode})", file=sys.stderr)
        return 1
    print("emulator.smoke=OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
