from __future__ import annotations

SCENARIO_INPUTS: dict[str, list[str]] = {
    "fight": [
        "keys ffe",
        "step 4",
        "keys fff",
        "step 450",
    ],
    "defend": [
        "keys f7f",
        "step 4",
        "keys fff",
        "step 15",
        "keys ffe",
        "step 4",
        "keys fff",
        "step 20",
        "keys f7f",
        "step 4",
        "keys fff",
        "step 15",
        "keys ffe",
        "step 4",
        "keys fff",
        "step 20",
        "keys ffe",
        "step 4",
        "keys fff",
        "step 450",
    ],
    "psyche_up": [
        "keys f7f",
        "step 4",
        "keys fff",
        "step 15",
        "keys ffe",
        "step 4",
        "keys fff",
        "step 20",
        "keys f7f",
        "step 4",
        "keys fff",
        "step 12",
        "keys f7f",
        "step 4",
        "keys fff",
        "step 12",
        "keys ffe",
        "step 4",
        "keys fff",
        "step 20",
        "keys ffe",
        "step 4",
        "keys fff",
        "step 450",
    ],
    "scout": [
        "keys f7f",
        "step 4",
        "keys fff",
        "step 10",
        "keys f7f",
        "step 4",
        "keys fff",
        "step 10",
        "keys f7f",
        "step 4",
        "keys fff",
        "step 10",
        "keys ffe",
        "step 4",
        "keys fff",
        "step 25",
        "keys ffe",
        "step 4",
        "keys fff",
        "step 550",
    ],
}

GDB_BREAKPOINTS = (
    "b *0x02188b9c\n"
    "commands\n"
    "silent\n"
    'printf "ACT_START atk=%d tgt=%d tokugi=%d mode=%d prng=0x%x:0x%x '
    'hp0=%d hp4=%d mp0=%d mp4=%d g0=%d g4=%d w0=%d w4=%d t0=%d t4=%d\\n", '
    "*(unsigned char*)0x0221e408, *(unsigned char*)0x0221e409, "
    "*(unsigned char*)0x0221e40a, *(unsigned char*)0x0221e400, "
    "*(unsigned int*)0x0209a764, *(unsigned int*)0x0209a768, "
    "*(unsigned short*)0x0221d4ce, *(unsigned short*)0x0221dcae, "
    "*(unsigned short*)0x0221d4d2, *(unsigned short*)0x0221dcb2, "
    "(*(unsigned char*)0x0221d615 >> 1) & 1, (*(unsigned char*)0x0221ddf5 >> 1) & 1, "
    "*(unsigned char*)0x0221d607, *(unsigned char*)0x0221dde7, "
    "*(unsigned char*)0x0221d62c & 7, *(unsigned char*)0x0221de0c & 7\n"
    "c\n"
    "end\n"
    "b *0x02188bcc\n"
    "commands\n"
    "silent\n"
    'printf "ACT_DONE prng=0x%x:0x%x r0_t=%d r0_v=%d r4_t=%d r4_v=%d g0=%d g4=%d\\n", '
    "*(unsigned int*)0x0209a764, *(unsigned int*)0x0209a768, "
    "*(unsigned char*)0x0221d2c0, *(short*)0x0221d2c2, "
    "*(unsigned char*)0x0221d2e0, *(short*)0x0221d2e2, "
    "(*(unsigned char*)0x0221d615 >> 1) & 1, (*(unsigned char*)0x0221ddf5 >> 1) & 1\n"
    "c\n"
    "end\n"
    "b *0x0219638c\n"
    "commands\n"
    "silent\n"
    'printf "APPLY_HP tgt=%d hp0=%d hp4=%d r0_v=%d r4_v=%d g0=%d g4=%d\\n", '
    "$r0, *(unsigned short*)0x0221d4ce, *(unsigned short*)0x0221dcae, "
    "*(short*)0x0221d2c2, *(short*)0x0221d2e2, "
    "(*(unsigned char*)0x0221d615 >> 1) & 1, (*(unsigned char*)0x0221ddf5 >> 1) & 1\n"
    "c\n"
    "end\n"
    "b *0x021a81ac\n"
    "commands\n"
    "silent\n"
    'printf "SCOUT_CALC dmg=%d rate=%d init_hp=%d hp=%d max_hp=%d\\n", '
    "$r0, *(unsigned char*)0x0221ddf0, *(unsigned short*)0x0221ddf2, "
    "*(unsigned short*)0x0221dcae, *(unsigned short*)0x0221dcb0\n"
    "c\n"
    "end\n"
    "b *0x021a843c\n"
    "commands\n"
    "silent\n"
    'printf "SCOUT_BP bp=%d\\n", $r0\n'
    "c\n"
    "end\n"
    "b *0x021a86a4\n"
    "commands\n"
    "silent\n"
    'printf "SCOUT_ROLL rounded_bp=%d prng=0x%x:0x%x\\n", '
    "$r6, *(unsigned int*)0x0209a764, *(unsigned int*)0x0209a768\n"
    "c\n"
    "end\n"
    "b *0x021a86e8\n"
    "commands\n"
    "silent\n"
    'printf "SCOUT_RESULT ok=%d\\n", $r0\n'
    "c\n"
    "end\n"
)


def build_gdb_script(port: int) -> str:
    return (
        "set pagination off\n"
        "set confirm off\n"
        "set architecture arm\n"
        f"target remote 127.0.0.1:{port}\n"
        f"{GDB_BREAKPOINTS}"
        "c\n"
        "quit\n"
    )
