from __future__ import annotations

import struct
import subprocess
from pathlib import Path

from unicorn import Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_R4,
    UC_ARM_REG_R5,
    UC_ARM_REG_R6,
    UC_ARM_REG_R7,
    UC_ARM_REG_SP,
)

STACK_TOP = 0x023F0000
RETURN_SENTINEL = 0x023FF000
OVERLAY1_RAM = 0x02184B40
DMG_TBL_ADDR = 0x02310000
TOK_TBL_ADDR = 0x02314000
ITEM_TBL_ADDR = 0x02320000
SLOT_BASE = 0x0221D438
SLOT_STRIDE = 0x1F8


def call_arm(mu: Uc, addr: int, r0: int = 0, r1: int = 0, r2: int = 0, r3: int = 0) -> int:
    mu.reg_write(UC_ARM_REG_SP, STACK_TOP)
    mu.reg_write(UC_ARM_REG_LR, RETURN_SENTINEL)
    mu.reg_write(UC_ARM_REG_R0, r0)
    mu.reg_write(UC_ARM_REG_R1, r1)
    mu.reg_write(UC_ARM_REG_R2, r2)
    mu.reg_write(UC_ARM_REG_R3, r3)
    mu.emu_start(addr, RETURN_SENTINEL, timeout=2_000_000)
    return mu.reg_read(UC_ARM_REG_R0)


def run_inspect(repo_root: Path, args: list[str]) -> str:
    proc = subprocess.run(
        ["cargo", "run", "--quiet", "--locked", "-p", "dqmj1-inspect", "--", *args],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout


def parse_kv(stdout: str) -> dict[str, str]:
    return dict(tok.split("=", 1) for tok in stdout.strip().split())


def to_i16(raw: int) -> int:
    return struct.unpack("<h", struct.pack("<H", raw & 0xFFFF))[0]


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


def read_nitrofs_tables(rom: bytes, rom_path: Path, repo_root: Path) -> tuple[bytes, bytes, bytes]:
    listing = run_inspect(repo_root, ["files", str(rom_path)])
    wanted = ("DamageTbl.bin", "TokugiDataTbl.bin", "ItemTbl.bin")
    offsets: dict[str, tuple[int, int]] = {}
    for line in listing.splitlines():
        parts = line.split("\t")
        if len(parts) == 4 and parts[1] in wanted:
            offsets[parts[1]] = (int(parts[2], 16), int(parts[3]))
    return tuple(rom[offsets[k][0] : offsets[k][0] + offsets[k][1]] for k in wanted)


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
    args = [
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
    ]
    return parse_kv(run_inspect(repo_root, args))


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


def check_item_heal_vectors(mu: Uc, rom_path: Path, repo_root: Path) -> int:
    checked = 0
    mu.mem_write(0x0221E400, bytes([0x80]))
    for item_id in (0, 1, 2, 3, 6, 8):
        mu.mem_write(0x02089430, struct.pack("<II", 7, 0x1234_5678))
        mu.mem_write(0x0221E40A, bytes([item_id]))
        arm_heal = to_i16(call_arm(mu, 0x02187934))
        cnt, val = struct.unpack("<II", mu.mem_read(0x02089430, 8))
        rust = parse_kv(
            run_inspect(repo_root, ["eval-item", str(rom_path), str(item_id), "7", "0x12345678"])
        )
        if (arm_heal, cnt, val) != (int(rust["heal"]), int(rust["prng_cnt"], 16), int(rust["prng_val"], 16)):
            raise AssertionError(f"item {item_id} mismatch: arm={(arm_heal,cnt,hex(val))} rust={rust}")
        checked += 1
    return checked


def setup_scout_ram(
    mu: Uc, atk_a: int, atk_t: int, hp_t: int, max_hp: int, init_hp: int, rate: int
) -> None:
    mu.mem_write(SLOT_BASE, bytes(SLOT_STRIDE * 8))
    mu.mem_write(0x0221E400, bytes(0x140))
    mu.mem_write(0x0221E400, bytes([0x80]))
    mu.mem_write(0x0221E408, bytes([0, 4]))
    mu.mem_write(0x0221E50A, bytes([4]))
    mu.mem_write(0x0221E530, struct.pack("<H", 10_000))
    mu.mem_write(SLOT_BASE + 0x96, struct.pack("<8H", 29, 29, 12, 12, atk_a, 8, 11, 8))
    b4 = SLOT_BASE + 4 * SLOT_STRIDE
    mu.mem_write(b4 + 0x96, struct.pack("<8H", hp_t, max_hp, 0, 0, atk_t, 5, 10, 12))
    mu.mem_write(b4 + 0x1D8, struct.pack("<BBH", rate, 0, init_hp))


def check_scout_vectors(mu: Uc, rom_path: Path, repo_root: Path) -> int:
    mu.mem_write(0x02054A40, struct.pack("<I", 0xE12FFF1E))
    vectors = [
        (7, 16, 8, 6, 8, 6, 100, 0x4383, 0xDAD2_ADC5),
        (3, 16, 8, 8, 8, 8, 100, 7, 0x1234_5678),
        (5, 16, 8, 8, 8, 6, 100, 7, 0x1234_5678),
        (9, 20, 8, 6, 8, 6, 100, 7, 0x1234_5678),
        (20, 50, 8, 2, 8, 6, 100, 7, 0x1234_5678),
        (7, 16, 8, 6, 8, 6, 0, 7, 0x1234_5678),
        (7, 16, 8, 6, 8, 6, 255, 7, 0x1234_5678),
        (7, 16, 40, 6, 8, 6, 100, 7, 0x1234_5678),
    ]
    for dmg, atk_a, atk_t, hp_t, max_hp, init_hp, rate, pcnt, pval in vectors:
        setup_scout_ram(mu, atk_a, atk_t, hp_t, max_hp, init_hp, rate)
        arm_bp = call_arm(mu, 0x021A81AC, dmg) & 0xFFFF
        mu.mem_write(0x0221E51C, struct.pack("<H", arm_bp))
        mu.mem_write(0x0221E508, bytes([2]))
        mu.mem_write(0x02089430, struct.pack("<II", pcnt, pval))
        arm_ok = call_arm(mu, 0x021A863C, 0)
        ncnt, nval = struct.unpack("<II", mu.mem_read(0x02089430, 8))
        args = [
            "eval-scout", str(rom_path), str(dmg), str(atk_a), str(atk_t), str(hp_t),
            str(max_hp), str(init_hp), str(rate), "0", hex(pcnt), hex(pval), "1",
        ]
        rust = parse_kv(run_inspect(repo_root, args))
        got = (int(rust["bp"]), int(rust["ok"]), int(rust["prng_cnt"], 16), int(rust["prng_val"], 16))
        if (arm_bp, arm_ok, ncnt, nval) != got:
            raise AssertionError(f"scout mismatch dmg={dmg} rate={rate}: arm={(arm_bp,arm_ok,ncnt,hex(nval))} rust={rust}")
    return len(vectors)


def check_init_score_vectors(mu: Uc, rom_path: Path, repo_root: Path) -> int:
    vectors = [
        (0, 11, 0), (4, 10, 0), (0, 11, 218), (1, 50, 0xF6),
        (2, 80, 0xC1), (3, 60, 0x45), (5, 40, 0x93), (0, 100, 148),
    ]
    r5_base, r4_base = 0x02330000, 0x02331000
    mu.mem_write(0x0221E400, bytes([0x80]))
    mu.mem_write(0x02089430, struct.pack("<II", 7, 0x1234_5678))
    arm_scores: list[str] = []
    for idx, (slot, agi, tid) in enumerate(vectors):
        r6 = slot * SLOT_STRIDE
        mu.mem_write(0x0221D4DA + r6, struct.pack("<H", agi))
        mu.mem_write(r4_base + r6, bytes([tid]))
        mu.mem_write(r5_base + 0x31, bytes([idx]))
        mu.reg_write(UC_ARM_REG_SP, STACK_TOP)
        mu.reg_write(UC_ARM_REG_R4, r4_base)
        mu.reg_write(UC_ARM_REG_R5, r5_base)
        mu.reg_write(UC_ARM_REG_R6, r6)
        mu.reg_write(UC_ARM_REG_R7, slot)
        mu.emu_start(0x02185980, 0x02185ACC, timeout=2_000_000)
        sc = struct.unpack("<h", mu.mem_read(0x0221BA3C + idx * 2, 2))[0]
        arm_scores.append(f"{slot}:{sc}")
    cnt, val = struct.unpack("<II", mu.mem_read(0x02089430, 8))
    rust = parse_kv(
        run_inspect(repo_root, ["eval-init", str(rom_path), "7", "0x12345678", *[f"{s}:{a}:{t}" for s, a, t in vectors]])
    )
    if (",".join(arm_scores), cnt, val) != (rust["scores"], int(rust["prng_cnt"], 16), int(rust["prng_val"], 16)):
        raise AssertionError(f"init_score mismatch: arm={(arm_scores,cnt,hex(val))} rust={rust}")
    return len(vectors)


def check_init_sort_vector(mu: Uc, rom_path: Path, repo_root: Path) -> int:
    r5_base = 0x02330000
    sort_entries = [(0, 100), (1, 100), (4, 150), (5, 100), (2, 50)]
    mu.mem_write(0x0221E400, bytes([0x80]))
    mu.mem_write(0x02089430, struct.pack("<II", 7, 0x1234_5678))
    mu.mem_write(r5_base + 0x31, bytes([len(sort_entries)]))
    for i, (sl, sc) in enumerate(sort_entries):
        mu.mem_write(r5_base + 0x32 + i, bytes([sl]))
        mu.mem_write(0x0221BA3C + i * 2, struct.pack("<h", sc))
    mu.reg_write(UC_ARM_REG_SP, STACK_TOP)
    mu.reg_write(UC_ARM_REG_R5, r5_base)
    mu.emu_start(0x021855CC, 0x0218565C, timeout=2_000_000)
    arm_order = ",".join(str(b) for b in mu.mem_read(r5_base + 0x32, len(sort_entries)))
    arm_sorted = ",".join(
        str(x) for x in struct.unpack(f"<{len(sort_entries)}h", mu.mem_read(0x0221BA3C, len(sort_entries) * 2))
    )
    scnt, sval = struct.unpack("<II", mu.mem_read(0x02089430, 8))
    rust = parse_kv(
        run_inspect(repo_root, ["eval-init-sort", str(rom_path), "7", "0x12345678", *[f"{sl}:{sc}" for sl, sc in sort_entries]])
    )
    got = (rust["order"], rust["scores"], int(rust["prng_cnt"], 16), int(rust["prng_val"], 16))
    if (arm_order, arm_sorted, scnt, sval) != got:
        raise AssertionError(f"init_sort mismatch: arm={(arm_order,arm_sorted,scnt,hex(sval))} rust={rust}")
    return 1


def check_overlay1_formulas_against_rust(
    mu: Uc, rom: bytes, rom_path: Path, repo_root: Path
) -> int:
    ov1, bss_sz = load_overlay1(rom)
    dmg_tbl, tok_tbl, item_tbl = read_nitrofs_tables(rom, rom_path, repo_root)
    mu.mem_write(OVERLAY1_RAM, ov1)
    mu.mem_write(OVERLAY1_RAM + len(ov1), bytes(bss_sz))
    mu.mem_write(DMG_TBL_ADDR, dmg_tbl)
    mu.mem_write(TOK_TBL_ADDR, tok_tbl)
    mu.mem_write(ITEM_TBL_ADDR, item_tbl)
    mu.mem_write(0x0221BA54, struct.pack("<I", DMG_TBL_ADDR))
    mu.mem_write(0x0216B7C0, struct.pack("<I", TOK_TBL_ADDR))
    mu.mem_write(0x0208BC8C + 4, struct.pack("<I", ITEM_TBL_ADDR + 8))
    return (
        check_phys_and_crit_vectors(mu, rom_path, repo_root)
        + check_spell_resistance_vectors(mu, rom_path, repo_root)
        + check_item_heal_vectors(mu, rom_path, repo_root)
        + check_scout_vectors(mu, rom_path, repo_root)
        + check_init_score_vectors(mu, rom_path, repo_root)
        + check_init_sort_vector(mu, rom_path, repo_root)
    )
