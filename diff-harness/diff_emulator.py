#!/usr/bin/env python3
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from emu_capture import capture_scenario, capture_scout_scenario

USAGE = (
    "usage: diff_emulator.py <rom.nds> [--smoke] "
    "[--capture <state.mln> --scenario <fight|defend|psyche_up> --out <trace.txt>] "
    "[--verify <trace.txt> [--check-divergence]] "
    "[--battle-roundtrip <state.mln>]"
)


def detect_emulators() -> dict[str, str | None]:
    headless = os.environ.get("MELONDS_HEADLESS_BIN") or shutil.which("melonds-headless")
    return {
        "desmume-cli": shutil.which("desmume-cli"),
        "melonDS": shutil.which("melonDS"),
        "melonds-headless": headless,
        "gdb-multiarch": shutil.which("gdb-multiarch"),
    }


def run_inspect_cmd(repo_root: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["cargo", "run", "--quiet", "--locked", "-p", "dqmj1-inspect", "--", *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )


def mutate_trace_for_divergence(raw: str) -> list[tuple[str, str]]:
    mutated: list[tuple[str, str]] = []
    amt_match = re.search(r"amount=(\d+)", raw)
    if amt_match:
        val = int(amt_match.group(1))
        mutated.append(("amount", raw.replace(amt_match.group(0), f"amount={val + 1}", 1)))
    prng_match = re.search(r"prng_after=0x([0-9a-fA-F]+):0x([0-9a-fA-F]+)", raw)
    if prng_match:
        cnt, val = prng_match.group(1), int(prng_match.group(2), 16) ^ 1
        mutated.append(
            ("prng_after", raw.replace(prng_match.group(0), f"prng_after=0x{cnt}:0x{val:08x}", 1))
        )
    hp_match = re.search(r"post_slot=(\d+) hp=(\d+)", raw)
    if hp_match:
        slot, val = hp_match.group(1), int(hp_match.group(2)) + 1
        mutated.append(("post_slot_hp", raw.replace(hp_match.group(0), f"post_slot={slot} hp={val}", 1)))
    ten_match = re.search(r"(post_slot=\d+[^\n]*tension=)(\d+)", raw)
    if ten_match:
        val = 0 if int(ten_match.group(2)) > 0 else 1
        mutated.append(("post_slot_tension", raw.replace(ten_match.group(0), f"{ten_match.group(1)}{val}", 1)))
    return mutated


def verify_trace_file(
    repo_root: Path, rom_path: Path, trace_path: Path, check_divergence: bool
) -> None:
    proc = run_inspect_cmd(repo_root, ["verify-battle-trace", str(rom_path), str(trace_path)])
    if proc.returncode != 0:
        raise RuntimeError(f"trace verification failed: {proc.stderr.strip()}")
    print(proc.stdout.strip())
    if not check_divergence:
        return
    cases = mutate_trace_for_divergence(trace_path.read_text(encoding="utf-8"))
    if len(cases) < 3:
        raise RuntimeError("could not construct all divergence mutations")
    with tempfile.TemporaryDirectory() as tmp:
        for name, content in cases:
            mut_path = Path(tmp) / f"mut_{name}.txt"
            mut_path.write_text(content, encoding="utf-8")
            bad = run_inspect_cmd(repo_root, ["verify-battle-trace", str(rom_path), str(mut_path)])
            if bad.returncode == 0 or "divergence" not in bad.stderr:
                raise RuntimeError(
                    f"voluntary divergence {name} was not rejected: rc={bad.returncode} err={bad.stderr}"
                )
            print(f"divergence.{name}=REJECTED ({bad.stderr.strip()})")


def verify_scout_capture(
    repo_root: Path, rom_path: Path, scout: dict[str, object], check_divergence: bool
) -> None:
    slots = {int(s["slot"]): s for s in scout["pre_slots"]}
    atk, tgt = slots[0], slots[4]
    roll_cnt, roll_val = str(scout["roll_prng"]).split(":", 1)
    proc = run_inspect_cmd(
        repo_root,
        [
            "eval-scout",
            str(rom_path),
            str(scout["dmg"]),
            str(atk["atk"]),
            str(tgt["atk"]),
            str(scout["hp"]),
            str(scout["max_hp"]),
            str(scout["init_hp"]),
            str(scout["rate"]),
            "0",
            roll_cnt,
            roll_val,
            "0",
        ],
    )
    if proc.returncode != 0:
        raise RuntimeError(f"eval-scout failed: {proc.stderr.strip()}")
    got = dict(tok.split("=", 1) for tok in proc.stdout.strip().split())
    expected = (int(scout["bp"]), int(scout["rounded_bp"]), int(scout["ok"]))
    actual = (int(got["bp"]), int(got["rounded_bp"]), int(got["ok"]))
    error = scout_divergence(expected, actual)
    if error is not None:
        raise RuntimeError(f"{error} ({proc.stdout.strip()})")
    print(f"{proc.stdout.strip()} status=OK")
    if not check_divergence:
        return
    mutations = {
        "scout_bp": (expected[0] + 1, expected[1], expected[2]),
        "scout_rounded_bp": (expected[0], expected[1] + 1, expected[2]),
        "scout_ok": (expected[0], expected[1], 1 - expected[2]),
    }
    for name, mutated in mutations.items():
        rejected = scout_divergence(mutated, actual)
        if rejected is None:
            raise RuntimeError(f"voluntary divergence {name} was not rejected")
        print(f"divergence.{name}=REJECTED ({rejected})")


def scout_divergence(expected: tuple[int, int, int], actual: tuple[int, int, int]) -> str | None:
    fields = ("bp", "rounded_bp", "ok")
    for field, want, got in zip(fields, expected, actual):
        if want != got:
            return f"scout divergence field {field}: expected {want}, got {got}"
    return None


def run_smoke(found: dict[str, str | None]) -> int:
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


VALUE_FLAGS = frozenset({"--battle-roundtrip", "--capture", "--scenario", "--out", "--verify"})
BOOL_FLAGS = frozenset({"--smoke", "--check-divergence"})


def unknown_flags(argv: list[str]) -> list[str]:
    unknown: list[str] = []
    idx = 0
    while idx < len(argv):
        token = argv[idx]
        if token in VALUE_FLAGS:
            idx += 2
            continue
        if token not in BOOL_FLAGS:
            unknown.append(token)
        idx += 1
    return unknown


def arg_value(argv: list[str], flag: str) -> str | None:
    if flag not in argv:
        return None
    idx = argv.index(flag)
    if idx + 1 >= len(argv):
        raise RuntimeError(f"missing value for {flag}")
    return argv[idx + 1]


def require_capture_tools(found: dict[str, str | None]) -> tuple[str, str]:
    emu_bin = found.get("melonds-headless")
    gdb_bin = found.get("gdb-multiarch")
    if not emu_bin or not gdb_bin:
        raise RuntimeError("melonds-headless and gdb-multiarch are required for capture")
    return emu_bin, gdb_bin


def run_battle_roundtrip(
    found: dict[str, str | None], repo_root: Path, rom_path: Path, state_path: Path
) -> int:
    emu_bin, gdb_bin = require_capture_tools(found)
    with tempfile.TemporaryDirectory() as tmp:
        for scen in ("fight", "defend", "psyche_up"):
            out_path = Path(tmp) / f"turn1_{scen}.txt"
            capture_scenario(emu_bin, gdb_bin, rom_path, state_path, scen, out_path)
            print(f"scenario={scen}")
            verify_trace_file(repo_root, rom_path, out_path, True)
        print("scenario=scout")
        scout = capture_scout_scenario(emu_bin, gdb_bin, rom_path, state_path)
        verify_scout_capture(repo_root, rom_path, scout, True)
    print("emulator.battle_roundtrip=OK")
    return 0


def dispatch_cli(
    argv: list[str], found: dict[str, str | None], repo_root: Path, rom_path: Path
) -> int:
    rejected = unknown_flags(argv)
    if rejected:
        print(f"error: unknown arguments {' '.join(rejected)}\n{USAGE}", file=sys.stderr)
        return 2
    if "--smoke" in argv:
        return run_smoke(found)
    roundtrip = arg_value(argv, "--battle-roundtrip")
    if roundtrip is not None:
        return run_battle_roundtrip(found, repo_root, rom_path, Path(roundtrip).resolve())
    cap_state = arg_value(argv, "--capture")
    if cap_state is not None:
        scen = arg_value(argv, "--scenario") or "fight"
        out_raw = arg_value(argv, "--out")
        if not out_raw:
            print("error: --capture requires --out <trace.txt>", file=sys.stderr)
            return 2
        emu_bin, gdb_bin = require_capture_tools(found)
        capture_scenario(emu_bin, gdb_bin, rom_path, Path(cap_state).resolve(), scen, Path(out_raw).resolve())
        print(f"capture.{scen}=OK ({out_raw})")
        return 0
    verify_raw = arg_value(argv, "--verify")
    if verify_raw is not None:
        verify_trace_file(repo_root, rom_path, Path(verify_raw).resolve(), "--check-divergence" in argv)
        return 0
    print(USAGE, file=sys.stderr)
    return 2


def main() -> int:
    if len(sys.argv) < 2:
        print(USAGE, file=sys.stderr)
        return 2
    rom_path = Path(sys.argv[1]).resolve()
    if not rom_path.is_file():
        print(f"error: missing rom {rom_path}", file=sys.stderr)
        return 1
    repo_root = Path(__file__).resolve().parent.parent
    found = detect_emulators()
    for name, path in found.items():
        print(f"emulator.{name}={path or 'ABSENT'}")
    return dispatch_cli(sys.argv[2:], found, repo_root, rom_path)


if __name__ == "__main__":
    raise SystemExit(main())
