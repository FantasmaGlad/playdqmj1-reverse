from __future__ import annotations

import os
import socket
import struct
import subprocess
import tempfile
import time
from pathlib import Path

from emu_scenarios import SCENARIO_INPUTS, build_gdb_script

SLOT_BASE = 0x0221D438
SLOT_STRIDE = 0x1F8
SLOT_COUNT = 8
RES_COUNT = 20


def pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def read_rom_game_code(rom_path: Path) -> str:
    with rom_path.open("rb") as fh:
        fh.seek(0x0C)
        return fh.read(4).decode("ascii")


def parse_slots(raw: bytes) -> list[dict[str, object]]:
    slots: list[dict[str, object]] = []
    for idx in range(SLOT_COUNT):
        block = raw[idx * SLOT_STRIDE : (idx + 1) * SLOT_STRIDE]
        hp, max_hp, mp, max_mp, atk, df, agi, wis = struct.unpack_from("<8H", block, 0x96)
        if max_hp == 0:
            continue
        slots.append(
            {
                "slot": idx,
                "side": 0 if idx < 4 else 1,
                "species": struct.unpack_from("<H", block, 0x20)[0],
                "level": block[0x85],
                "hp": hp,
                "max_hp": max_hp,
                "init_hp": struct.unpack_from("<H", block, 0x1DA)[0],
                "scout_rate": block[0x1D8],
                "mp": mp,
                "max_mp": max_mp,
                "atk": atk,
                "def": df,
                "agi": agi,
                "wis": wis,
                "guard": (block[0x1DD] >> 1) & 1,
                "wake": 1 if block[0x1CF] != 0 else 0,
                "barrier": 0,
                "tension": block[0x1F4] & 7,
                "res": list(block[0x63 : 0x63 + RES_COUNT]),
            }
        )
    return slots


def parse_kv_line(line: str) -> dict[str, str]:
    return dict(tok.split("=", 1) for tok in line.split()[1:] if "=" in tok)


def parse_gdb_events(gdb_stdout: str) -> list[dict[str, object]]:
    actions: list[dict[str, object]] = []
    cur: dict[str, object] | None = None
    for raw in gdb_stdout.splitlines():
        if raw.startswith("ACT_START "):
            kv = parse_kv_line(raw)
            cur = {
                "actor": int(kv["atk"]),
                "target": int(kv["tgt"]),
                "tokugi": int(kv["tokugi"]),
                "mode": int(kv["mode"]),
                "prng_before": kv["prng"],
                "hp": {0: int(kv["hp0"]), 4: int(kv["hp4"])},
                "mp": {0: int(kv["mp0"]), 4: int(kv["mp4"])},
                "wake": {0: int(kv["w0"]), 4: int(kv["w4"])},
            }
            actions.append(cur)
        elif raw.startswith("ACT_DONE ") and cur is not None:
            kv = parse_kv_line(raw)
            tgt = int(cur["target"])
            cur["prng_after"] = kv["prng"]
            cur["guard_after"] = {0: int(kv["g0"]), 4: int(kv["g4"])}
            tokugi = int(cur["tokugi"])
            if tokugi == 218:
                cur["outcome"] = "guarded"
                cur["amount"] = 0
                cur["target_hp_after"] = cur["hp"][tgt]
                cur["target_wake_after"] = cur["wake"][tgt]
            elif tokugi == 220:
                cur["outcome"] = "tension_up"
                cur["amount"] = int(kv["r0_v"] if tgt == 0 else kv["r4_v"])
                cur["target_hp_after"] = cur["hp"][tgt]
                cur["target_wake_after"] = cur["wake"][tgt]
            else:
                cur["outcome"] = "hit_damage"
                cur["amount"] = int(kv["r0_v"] if tgt == 0 else kv["r4_v"])
        elif raw.startswith("APPLY_HP ") and cur is not None:
            kv = parse_kv_line(raw)
            tgt = int(kv["tgt"])
            amt = max(0, int(kv["r0_v"] if tgt == 0 else kv["r4_v"]))
            pre_hp = int(kv["hp0"] if tgt == 0 else kv["hp4"])
            cur["amount"] = amt
            cur["target_hp_after"] = max(0, pre_hp - amt)
            cur["target_wake_after"] = 0 if amt > 0 else cur["wake"][tgt]
            cur["guard_after"] = {0: int(kv["g0"]), 4: int(kv["g4"])}
    return actions


def parse_scout_events(gdb_stdout: str) -> dict[str, object]:
    ev: dict[str, object] = {}
    for raw in gdb_stdout.splitlines():
        if raw.startswith("SCOUT_CALC "):
            kv = parse_kv_line(raw)
            ev["dmg"] = int(kv["dmg"])
            ev["rate"] = int(kv["rate"])
            ev["init_hp"] = int(kv["init_hp"])
            ev["hp"] = int(kv["hp"])
            ev["max_hp"] = int(kv["max_hp"])
        elif raw.startswith("SCOUT_BP "):
            ev["bp"] = int(parse_kv_line(raw)["bp"])
        elif raw.startswith("SCOUT_ROLL "):
            kv = parse_kv_line(raw)
            ev["rounded_bp"] = int(kv["rounded_bp"])
            ev["roll_prng"] = kv["prng"]
        elif raw.startswith("SCOUT_RESULT "):
            ev["ok"] = int(parse_kv_line(raw)["ok"])
    return ev


def format_trace_v1(
    game_code: str,
    pre_slots: list[dict[str, object]],
    post_slots: list[dict[str, object]],
    actions: list[dict[str, object]],
) -> str:
    mode = int(actions[0]["mode"]) if actions else 0
    first_prng = str(actions[0]["prng_before"]) if actions else "0x0:0x0"
    lines = [
        "format=dqmj1-trace-v1",
        f"rom_game_code={game_code}",
        f"mode={mode}",
        "turn_before=0",
        "player_side_bit=0",
        "enemy_side_bit=4",
        f"prng_solo_before={first_prng}",
        "prng_synced_before=0x0:0x0",
    ]
    for s in pre_slots:
        res_csv = ",".join(str(x) for x in s["res"])
        lines.append(
            f"slot={s['slot']} side={s['side']} species={s['species']} level={s['level']} "
            f"hp={s['hp']}/{s['max_hp']} mp={s['mp']}/{s['max_mp']} "
            f"atk={s['atk']} def={s['def']} agi={s['agi']} wis={s['wis']} "
            f"guard={s['guard']} wake={s['wake']} barrier={s['barrier']} "
            f"tension={s['tension']} res={res_csv}"
        )
    for act in actions:
        tgt, actor = int(act["target"]), int(act["actor"])
        guard_map, mp_map = act["guard_after"], act["mp"]
        lines.append(
            f"action actor={actor} target={tgt} tokugi={act['tokugi']} crit=0 "
            f"prng_before={act['prng_before']} prng_after={act['prng_after']} "
            f"outcome={act['outcome']} amount={act['amount']} "
            f"target_hp={act['target_hp_after']} actor_mp={mp_map[actor]} "
            f"target_guard={guard_map[tgt]} target_wake={act['target_wake_after']}"
        )
    lines.append("post_turn=1")
    for s in post_slots:
        lines.append(
            f"post_slot={s['slot']} hp={s['hp']} mp={s['mp']} guard={s['guard']} "
            f"wake={s['wake']} tension={s['tension']}"
        )
    return "\n".join(lines) + "\n"


def run_gdb_session(
    emu_bin: str, gdb_bin: str, rom_path: Path, savestate_path: Path, scenario: str
) -> tuple[str, str]:
    port = pick_free_port()
    with tempfile.NamedTemporaryFile("w", suffix=".gdb", delete=False) as tf:
        tf.write(build_gdb_script(port))
        gdb_script_path = Path(tf.name)
    emu: subprocess.Popen[str] | None = None
    try:
        emu = subprocess.Popen(
            [
                emu_bin,
                "--rom",
                str(rom_path),
                "--load-state",
                str(savestate_path),
                "--gdb-port",
                str(port),
                "--gdb-break",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        assert emu.stdout is not None and emu.stdin is not None
        emu.stdout.readline()
        read_cmd = f"read {SLOT_BASE:08x} {SLOT_STRIDE * SLOT_COUNT}"
        cmds = [read_cmd] + SCENARIO_INPUTS[scenario] + [read_cmd, "quit"]
        emu.stdin.write("\n".join(cmds) + "\n")
        emu.stdin.flush()
        time.sleep(0.3)
        gdb = subprocess.run(
            [gdb_bin, "-nx", "-batch", "-x", str(gdb_script_path)],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        emu_out, _ = emu.communicate(timeout=20)
        return emu_out, gdb.stdout
    finally:
        if emu is not None and emu.poll() is None:
            emu.kill()
            emu.communicate()
        os.unlink(gdb_script_path)


def capture_scenario(
    emu_bin: str,
    gdb_bin: str,
    rom_path: Path,
    savestate_path: Path,
    scenario: str,
    out_path: Path,
) -> None:
    if scenario not in SCENARIO_INPUTS or scenario == "scout":
        raise RuntimeError(f"unsupported trace scenario: {scenario}")
    emu_out, gdb_out = run_gdb_session(emu_bin, gdb_bin, rom_path, savestate_path, scenario)
    mem_dumps = [
        bytes.fromhex(line.split()[2])
        for line in emu_out.splitlines()
        if line.startswith("MEM 0x221d438 ")
    ]
    if len(mem_dumps) < 2:
        raise RuntimeError("capture did not produce pre/post combatant RAM dumps")
    actions = parse_gdb_events(gdb_out)
    if not actions:
        raise RuntimeError("capture recorded zero battle actions")
    trace_text = format_trace_v1(
        read_rom_game_code(rom_path),
        parse_slots(mem_dumps[0]),
        parse_slots(mem_dumps[-1]),
        actions,
    )
    out_path.write_text(trace_text, encoding="utf-8")


def capture_scout_scenario(
    emu_bin: str, gdb_bin: str, rom_path: Path, savestate_path: Path
) -> dict[str, object]:
    emu_out, gdb_out = run_gdb_session(emu_bin, gdb_bin, rom_path, savestate_path, "scout")
    mem_dumps = [
        bytes.fromhex(line.split()[2])
        for line in emu_out.splitlines()
        if line.startswith("MEM 0x221d438 ")
    ]
    if not mem_dumps:
        raise RuntimeError("scout capture did not produce combatant RAM dump")
    scout = parse_scout_events(gdb_out)
    for key in ("dmg", "bp", "rounded_bp", "roll_prng", "ok"):
        if key not in scout:
            raise RuntimeError(f"scout capture missing {key}")
    scout["pre_slots"] = parse_slots(mem_dumps[0])
    return scout
