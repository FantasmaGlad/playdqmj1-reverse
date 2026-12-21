#!/usr/bin/env python3
from __future__ import annotations

import struct
import subprocess
import sys
from pathlib import Path

from unicorn import UC_ARCH_ARM, UC_MODE_ARM, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
)

RAM_BASE = 0x02000000
RAM_SIZE = 0x00400000
STACK_TOP = 0x023F0000
RETURN_SENTINEL = 0x023FF000
OVERLAY1_RAM = 0x02184B40
DMG_TBL_ADDR = 0x02310000
TOK_TBL_ADDR = 0x02314000
SLOT_BASE = 0x0221D438
SLOT_STRIDE = 0x1F8


def load_arm9(rom: bytes) -> bytes:
    arm9_off, arm9_ram, arm9_size = (
        struct.unpack_from("<I", rom, 0x20)[0],
        struct.unpack_from("<I", rom, 0x28)[0],
        struct.unpack_from("<I", rom, 0x2C)[0],
    )
    if arm9_ram != RAM_BASE:
        raise RuntimeError(f"unexpected arm9 ram base: {arm9_ram:#x}")
    return rom[arm9_off : arm9_off + arm9_size]


def load_overlay1(rom: bytes) -> tuple[bytes, int]:
    ovt9_off = struct.unpack_from("<I", rom, 0x50)[0]
    fat_off = struct.unpack_from("<I", rom, 0x48)[0]
    ov_id, ram_addr, ram_sz, bss_sz, _, _, file_id, flags = struct.unpack_from(
        "<8I", rom, ovt9_off + 32
    )
    if ov_id != 1 or ram_addr != OVERLAY1_RAM or (flags & 0x01000000) != 0:
        raise RuntimeError(f"unexpected overlay 1 header: id={ov_id} ram={ram_addr:#x}")
    start, end = struct.unpack_from("<2I", rom, fat_off + file_id * 8)
    data = rom[start:end]
    if len(data) != ram_sz:
        raise RuntimeError(f"overlay 1 size mismatch: {len(data)} != {ram_sz}")
    return data, bss_sz


def read_nitrofs_tables(rom: bytes, rom_path: Path, repo_root: Path) -> tuple[bytes, bytes]:
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--locked", "-p", "dqmj1-inspect", "--", "files", str(rom_path)],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=True,
    )
    offsets: dict[str, tuple[int, int]] = {}
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 4 and parts[1] in ("DamageTbl.bin", "TokugiDataTbl.bin"):
            offsets[parts[1]] = (int(parts[2], 16), int(parts[3]))
    dmg_off, dmg_len = offsets["DamageTbl.bin"]
    tok_off, tok_len = offsets["TokugiDataTbl.bin"]
    return rom[dmg_off : dmg_off + dmg_len], rom[tok_off : tok_off + tok_len]


def make_arm9_emu(arm9: bytes) -> Uc:
    mu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    mu.mem_map(RAM_BASE, RAM_SIZE)
    mu.mem_write(RAM_BASE, arm9)
    mu.reg_write(UC_ARM_REG_SP, STACK_TOP)
    return mu


def call_arm(mu: Uc, addr: int, r0: int = 0, r1: int = 0, r2: int = 0, r3: int = 0) -> int:
    mu.reg_write(UC_ARM_REG_SP, STACK_TOP)
    mu.reg_write(UC_ARM_REG_LR, RETURN_SENTINEL)
    mu.reg_write(UC_ARM_REG_R0, r0)
    mu.reg_write(UC_ARM_REG_R1, r1)
    mu.reg_write(UC_ARM_REG_R2, r2)
    mu.reg_write(UC_ARM_REG_R3, r3)
    mu.emu_start(addr, RETURN_SENTINEL, timeout=2_000_000)
    return mu.reg_read(UC_ARM_REG_R0)


def check_game_prng(mu: Uc) -> None:
    counter = 0x1357_2468
    value = 0x9ABC_DEF1
    call_arm(mu, 0x0203E634, value, counter)
    for step in range(256):
        got = call_arm(mu, 0x0203E650)
        expected = (value + ((counter + (value >> 1) + 0x795B_3D1F) & 0xFFFFFFFF)) & 0xFFFFFFFF
        counter = (counter + 1) & 0xFFFFFFFF
        value = expected
        if got != expected:
            raise AssertionError(f"game_prng mismatch at step {step}: got {got:#x}, expected {expected:#x}")


def check_battle_synced_prng(mu: Uc) -> None:
    mu.mem_write(0x0221E400, bytes([0x80]))
    counter = 0x0000_0007
    value = 0x1234_5678
    mu.mem_write(0x02089430, struct.pack("<II", counter, value))
    for step in range(256):
        got = call_arm(mu, 0x02035830)
        expected = (value + ((counter + (value >> 1) + 0x795B_3D1F) & 0xFFFFFFFF)) & 0xFFFFFFFF
        counter = (counter + 1) & 0xFFFFFFFF
        value = expected
        if got != expected:
            raise AssertionError(f"battle_prng mismatch at step {step}: got {got:#x}, expected {expected:#x}")


def check_ansi_lcg(mu: Uc) -> None:
    state = 0x0000_BEEF
    call_arm(mu, 0x0201D260, state)
    for step in range(256):
        got = call_arm(mu, 0x0201D22C)
        state = (state * 0x41C6_4E6D + 0x3039) & 0xFFFFFFFF
        expected = (state >> 16) & 0x7FFF
        if got != expected:
            raise AssertionError(f"ansi_rand mismatch at step {step}: got {got:#x}, expected {expected:#x}")


def check_save_slot_against_rust(mu: Uc, repo_root: Path) -> None:
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--locked", "-p", "dqmj1-inspect", "--", "emit-sample-save"],
        cwd=str(repo_root),
        capture_output=True,
        check=True,
    )
    slot_bytes = proc.stdout
    if len(slot_bytes) != 0xA644:
        raise AssertionError(f"unexpected sample save length: {len(slot_bytes)}")
    slot_addr = 0x02300000
    mu.mem_write(slot_addr, slot_bytes)
    arm9_checksum = call_arm(mu, 0x0205B6CC, slot_addr)
    rust_checksum = struct.unpack_from("<I", slot_bytes, 12)[0]
    if arm9_checksum != rust_checksum:
        raise AssertionError(f"save checksum mismatch: arm9={arm9_checksum:#x}, rust={rust_checksum:#x}")
    if call_arm(mu, 0x0205BB04, slot_addr) != 1:
        raise AssertionError("arm9 save_slot_validate rejected rust slot")
    corrupted = bytearray(slot_bytes)
    corrupted[0x70] ^= 0x01
    mu.mem_write(slot_addr, bytes(corrupted))
    if call_arm(mu, 0x0205BB04, slot_addr) != 0:
        raise AssertionError("arm9 save_slot_validate accepted corrupted slot")


def setup_battle_ram(
    mu: Uc, atk: int, df: int, wis: int, lvl: int, tension: int, tokugi: int, res_tier: int
) -> None:
    mu.mem_write(0x0221D2BC, bytes(64))
    mu.mem_write(SLOT_BASE, bytes(SLOT_STRIDE * 8))
    mu.mem_write(0x0221E400, bytes(64))
    mu.mem_write(0x0221E400, bytes([0x80]))
    mu.mem_write(0x0221E408, bytes([0, 4, tokugi]))
    mu.mem_write(0x02089430, struct.pack("<II", 7, 0x1234_5678))
    for slot in (0, 4):
        base = SLOT_BASE + slot * SLOT_STRIDE
        mu.mem_write(base + 0x63, bytes([res_tier] * 20))
        mu.mem_write(base + 0x85, bytes([lvl]))
        mu.mem_write(base + 0x96, struct.pack("<8H", 100, 100, 50, 50, atk, df, 25, wis))
        mu.mem_write(base + 0x1D8, struct.pack("<H", 100))
    mu.mem_write(SLOT_BASE + 0x1F4, bytes([tension & 0x07]))


def eval_rust_formula(
    repo_root: Path,
    rom_path: Path,
    kind: str,
    atk: int,
    df: int,
    wis: int,
    lvl: int,
    tension: int,
    tokugi: int,
    res_tier: int,
) -> dict[str, str]:
    proc = subprocess.run(
        [
            "cargo",
            "run",
            "--quiet",
            "--locked",
            "-p",
            "dqmj1-inspect",
            "--",
            "eval-formula",
            str(rom_path),
            kind,
            str(atk),
            str(df),
            str(wis),
            str(lvl),
            str(tension),
            str(tokugi),
            str(res_tier),
            "7",
            "0x12345678",
        ],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=True,
    )
    return dict(tok.split("=", 1) for tok in proc.stdout.strip().split())


def to_i16(raw: int) -> int:
    return struct.unpack("<h", struct.pack("<H", raw & 0xFFFF))[0]


def check_phys_and_crit_vectors(mu: Uc, rom_path: Path, repo_root: Path) -> int:
    checked = 0
    for atk, df, tension in [(10, 40, 0), (30, 50, 0), (22, 10, 0), (80, 40, 0), (80, 40, 2), (200, 30, 4)]:
        setup_battle_ram(mu, atk, df, 120, 5, tension, 0, 1)
        arm_raw = to_i16(call_arm(mu, 0x02187114, 4))
        cnt, val = struct.unpack("<II", mu.mem_read(0x02089430, 8))
        rust = eval_rust_formula(repo_root, rom_path, "phys", atk, df, 120, 5, tension, 0, 1)
        if (arm_raw, cnt, val) != (int(rust["raw"]), int(rust["prng_cnt"], 16), int(rust["prng_val"], 16)):
            raise AssertionError(f"phys mismatch ({atk},{df},{tension}): arm={(arm_raw,cnt,hex(val))} rust={rust}")
        checked += 1
    for atk in (22, 80, 350):
        setup_battle_ram(mu, atk, 40, 120, 5, 0, 0, 1)
        call_arm(mu, 0x02189218)
        arm_raw = struct.unpack("<h", mu.mem_read(0x0221D2E2, 2))[0]
        cnt, val = struct.unpack("<II", mu.mem_read(0x02089430, 8))
        rust = eval_rust_formula(repo_root, rom_path, "crit", atk, 40, 120, 5, 0, 0, 1)
        if (arm_raw, cnt, val) != (int(rust["raw"]), int(rust["prng_cnt"], 16), int(rust["prng_val"], 16)):
            raise AssertionError(f"crit mismatch ({atk}): arm={(arm_raw,cnt,hex(val))} rust={rust}")
        checked += 1
    return checked


def check_spell_resistance_vectors(mu: Uc, rom_path: Path, repo_root: Path) -> int:
    checked = 0
    for tier in range(8):
        setup_battle_ram(mu, 80, 40, 120, 5, 0, 1, tier)
        arm_raw = to_i16(call_arm(mu, 0x021874B8, 4))
        cnt, val = struct.unpack("<II", mu.mem_read(0x02089430, 8))
        mu.mem_write(0x0221D2DC, struct.pack("<IBBh", 1, 1, 0, arm_raw))
        arm_final = to_i16(call_arm(mu, 0x021A7C8C, 4))
        res_flags, res_type = struct.unpack("<IB", mu.mem_read(0x0221D2DC, 5))
        rust = eval_rust_formula(repo_root, rom_path, "spell", 80, 40, 120, 5, 0, 1, tier)
        if (arm_raw, cnt, val) != (int(rust["raw"]), int(rust["prng_cnt"], 16), int(rust["prng_val"], 16)):
            raise AssertionError(f"spell raw mismatch (tier={tier}): arm={(arm_raw,cnt,hex(val))} rust={rust}")
        expected_final = 0 if rust["outcome"] == "immune" else int(rust["final"])
        if tier == 6 and (res_flags & 2) == 0:
            raise AssertionError(f"expected bounce flag at tier 6, got flags={res_flags:#x}")
        if tier == 7 and res_type != 5:
            raise AssertionError(f"expected absorb type=5 at tier 7, got type={res_type}")
        if arm_final != expected_final:
            raise AssertionError(f"spell final mismatch (tier={tier}): arm={arm_final} rust={rust}")
        checked += 1
    return checked


def check_overlay1_formulas_against_rust(
    mu: Uc, rom: bytes, rom_path: Path, repo_root: Path
) -> int:
    ov1, bss_sz = load_overlay1(rom)
    dmg_tbl, tok_tbl = read_nitrofs_tables(rom, rom_path, repo_root)
    mu.mem_write(OVERLAY1_RAM, ov1)
    mu.mem_write(OVERLAY1_RAM + len(ov1), bytes(bss_sz))
    mu.mem_write(DMG_TBL_ADDR, dmg_tbl)
    mu.mem_write(TOK_TBL_ADDR, tok_tbl)
    mu.mem_write(0x0221BA54, struct.pack("<I", DMG_TBL_ADDR))
    mu.mem_write(0x0216B7C0, struct.pack("<I", TOK_TBL_ADDR))
    return check_phys_and_crit_vectors(mu, rom_path, repo_root) + check_spell_resistance_vectors(
        mu, rom_path, repo_root
    )


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: diff_arm9.py <rom.nds>", file=sys.stderr)
        return 2
    rom_path = Path(sys.argv[1]).resolve()
    repo_root = Path(__file__).resolve().parent.parent
    rom = rom_path.read_bytes()
    mu = make_arm9_emu(load_arm9(rom))
    check_game_prng(mu)
    check_battle_synced_prng(mu)
    check_ansi_lcg(mu)
    check_save_slot_against_rust(mu, repo_root)
    ov1_vectors = check_overlay1_formulas_against_rust(mu, rom, rom_path, repo_root)
    print(
        f"diff_arm9=OK (game_prng=256/256, battle_prng=256/256, ansi_lcg=256/256, "
        f"save_checksum=OK, save_validate=OK, overlay1_formulas={ov1_vectors}/{ov1_vectors})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
