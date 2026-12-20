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


def load_arm9(rom_path: Path) -> bytes:
    rom = rom_path.read_bytes()
    arm9_off, arm9_ram, arm9_size = (
        struct.unpack_from("<I", rom, 0x20)[0],
        struct.unpack_from("<I", rom, 0x28)[0],
        struct.unpack_from("<I", rom, 0x2C)[0],
    )
    if arm9_ram != RAM_BASE:
        raise RuntimeError(f"unexpected arm9 ram base: {arm9_ram:#x}")
    return rom[arm9_off : arm9_off + arm9_size]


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
    valid = call_arm(mu, 0x0205BB04, slot_addr)
    if valid != 1:
        raise AssertionError(f"arm9 save_slot_validate rejected rust slot: {valid}")
    corrupted = bytearray(slot_bytes)
    corrupted[0x70] ^= 0x01
    mu.mem_write(slot_addr, bytes(corrupted))
    rejected = call_arm(mu, 0x0205BB04, slot_addr)
    if rejected != 0:
        raise AssertionError(f"arm9 save_slot_validate accepted corrupted slot: {rejected}")


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: diff_arm9.py <rom.nds>", file=sys.stderr)
        return 2
    rom_path = Path(sys.argv[1]).resolve()
    repo_root = Path(__file__).resolve().parent.parent
    arm9 = load_arm9(rom_path)
    mu = make_arm9_emu(arm9)
    check_game_prng(mu)
    check_battle_synced_prng(mu)
    check_ansi_lcg(mu)
    check_save_slot_against_rust(mu, repo_root)
    print("diff_arm9=OK (game_prng=256/256, battle_prng=256/256, ansi_lcg=256/256, save_checksum=OK, save_validate=OK)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
