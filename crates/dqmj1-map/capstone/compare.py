"""Compare every instruction of dqmj1-map decode with capstone.

usage: compare.py <dqmj1-map> <rom.nds> [<module>...]

Exit status: 0 when both decoders agree on every instruction of a function, apart from the
registers that capstone is known to omit, 1 otherwise.
Words outside the functions are data: their differences are listed by cause.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import NamedTuple

import capstone
from capstone import arm

SHOWN = 8
OMITTED_BY_CAPSTONE = {
    "arm reads smlal": "the accumulator is read",
    "arm reads umlal": "the accumulator is read",
    "arm writes stmdb": "the base register is written back",
    "arm writes mrc": "the destination is written",
    "arm writes svc": "the BIOS returns in r0, r1 and r3",
    "thumb writes svc": "the BIOS returns in r0, r1 and r3",
}
REGISTERS = [arm.ARM_REG_R0 + index for index in range(13)]
REGISTERS += [arm.ARM_REG_SP, arm.ARM_REG_LR, arm.ARM_REG_PC]
INDEX = {register: index for index, register in enumerate(REGISTERS)}
LATER = re.compile(
    r"^(movw|movt|mls|umaal|ldrex|strex|clrex|bfc|bfi|sbfx|ubfx|rbit|rev|sxt|uxt|usad|ssat|usat|sel|pkh"
    r"|[su]div|sm[lmu][as]l?[ds]|smm|srs|rfe|cps|setend|nop|yield|wfe|wfi|sev|dbg|dmb|dsb|isb|smc|bxj|pldw|pli"
    r"|hvc|ldrht|ldrsbt|ldrsht|strht|[suhq]+(add|sub|asx|sax)|cbn?z|it|hint|csdb|esb|pssbb|ssbb|udf|v[a-z]|f[a-z]"
    r"|lda|stl|crc32|hlt|sevl|eret|tsb|aes|sha)"
)


class Line(NamedTuple):
    is_code: bool
    mode: str
    address: int
    size: int
    conditional: bool
    reads: int
    writes: int
    flow: str
    effect: str


def read_line(text: str) -> Line:
    words, _, effect = text.partition(" | ")
    place, mode, address, size, conditional, reads, writes, flow = words.split(" ", 7)
    return Line(place == "code", mode, int(address, 16), int(size), conditional == "1", int(reads, 16), int(writes, 16), flow, effect)


def mask(registers: list[int]) -> int:
    return sum(1 << INDEX[register] for register in set(registers) if register in INDEX)


def target(text: str) -> int | None:
    found = re.search(r"target: (\d+)", text)
    return int(found[1]) if found else None


def kind_of(instruction: capstone.CsInsn) -> tuple[str, int | None]:
    operands = instruction.operands
    if instruction.id in (arm.ARM_INS_B, arm.ARM_INS_BL, arm.ARM_INS_BLX) and operands[0].type == arm.ARM_OP_IMM:
        name = "Jump" if instruction.id == arm.ARM_INS_B else "Call"
        return name, operands[0].imm & 0xFFFFFFFF
    if instruction.id == arm.ARM_INS_BLX:
        return "CallRegister", None
    _, written = instruction.regs_access()
    if instruction.id == arm.ARM_INS_BX or arm.ARM_REG_PC in written:
        return "Leaves", None
    return "Next", None


def accesses(instruction: capstone.CsInsn) -> tuple[int, int]:
    read, written = (mask(registers) for registers in instruction.regs_access())
    for operand in instruction.operands:
        by_register = operand.shift.type >= arm.ARM_SFT_ASR_REG
        if operand.type == arm.ARM_OP_REG and by_register:
            read |= mask([operand.shift.value])
        if operand.type == arm.ARM_OP_REG and instruction.id == arm.ARM_INS_BX:
            read |= mask([operand.reg])
    return read & 0x7FFF, written & 0x7FFF


def refusal(line: Line, instruction: capstone.CsInsn) -> str:
    if line.mode == "thumb" and instruction.size == 4:
        return "later architecture Thumb-2"
    later = LATER.match(instruction.mnemonic)
    if later:
        return f"later architecture {later[1]}"
    return f"refused {instruction.mnemonic}"


def difference(line: Line, instruction: capstone.CsInsn | None) -> str | None:
    invalid = line.flow == "Invalid"
    if instruction is None:
        return None if invalid else "capstone refuses it"
    if invalid:
        return refusal(line, instruction)
    if instruction.size != line.size:
        return "size"
    kind, aim = kind_of(instruction)
    ours = line.flow.split(" ")[0]
    if ours in ("Return", "JumpRegister", "JumpLoaded", "Table"):
        ours = "Leaves"
    if ours != kind:
        return f"flow {ours} against {kind}"
    if aim is not None and target(line.flow) != aim:
        return "target"
    if line.conditional != (instruction.cc not in (arm.ARM_CC_AL, arm.ARM_CC_INVALID)):
        return "condition"
    read, written = accesses(instruction)
    if written != line.writes & 0x7FFF:
        return f"writes {instruction.mnemonic}"
    if read != line.reads & 0x7FFF:
        return f"reads {instruction.mnemonic}"
    return literal(line, instruction)


def literal(line: Line, instruction: capstone.CsInsn) -> str | None:
    found = re.search(r"Literal .*address: (\d+)", line.effect)
    memory = next((o.mem for o in instruction.operands if o.type == arm.ARM_OP_MEM), None)
    expected = memory is not None and memory.base == arm.ARM_REG_PC and memory.index == 0
    loads = instruction.mnemonic.startswith("ldr")
    if bool(found) != (expected and loads):
        return "literal"
    if not found:
        return None
    pipeline = 8 if line.mode == "arm" else 4
    address = ((line.address + pipeline) & ~3) + memory.disp
    return None if address & 0xFFFFFFFF == int(found[1]) else "literal address"


def compare(tool: str, rom: str, module: str, image: bytes, base: int) -> dict[str, list[str]]:
    run = subprocess.run([tool, "decode", rom, module], check=True, capture_output=True, text=True)
    engines = {}
    for mode, flag in (("arm", capstone.CS_MODE_ARM), ("thumb", capstone.CS_MODE_THUMB)):
        engines[mode] = capstone.Cs(capstone.CS_ARCH_ARM, flag)
        engines[mode].detail = True
    found: dict[str, list[str]] = {}
    for text in run.stdout.splitlines():
        line = read_line(text)
        offset = line.address - base
        size = 4 if line.mode == "arm" else max(line.size, 2)
        code = image[offset : offset + 4 if line.mode == "thumb" else offset + size]
        instruction = next(engines[line.mode].disasm(code, line.address, 1), None)
        cause = difference(line, instruction)
        key = f"{'code' if line.is_code else 'other'} {line.mode} {cause or 'same'}"
        shown = instruction and f"{instruction.mnemonic} {instruction.op_str}"
        found.setdefault(key, []).append(f"{line.address:#010x} {code.hex()} {line.flow} {line.effect} {shown}")
    return found


def main() -> int:
    tool, rom, *modules = sys.argv[1:]
    total: dict[str, list[str]] = {}
    with tempfile.TemporaryDirectory() as folder:
        subprocess.run([tool, "images", rom, folder], check=True)
        for text in (Path(folder) / "layout.txt").read_text().splitlines():
            word, module, address, *_ = text.split(" ")
            if word != "module" or (modules and module not in modules):
                continue
            image = (Path(folder) / f"{module}.bin").read_bytes()
            for cause, places in compare(tool, rom, module, image, int(address, 16)).items():
                total.setdefault(cause, []).extend(f"{module} {place}" for place in places)
    for cause in sorted(total, key=lambda cause: -len(total[cause])):
        print(len(total[cause]), cause)
        if not cause.endswith(" same"):
            print("\n".join(f"    {place}" for place in total[cause][:SHOWN]))
    unknown = {}
    for cause, places in total.items():
        place, _, reason = cause.partition(" ")
        if place == "other" or reason.endswith(" same"):
            continue
        if reason in OMITTED_BY_CAPSTONE:
            print(f"{len(places)} {cause}: {OMITTED_BY_CAPSTONE[reason]}, capstone omits it")
        else:
            unknown[cause] = len(places)
    differs = sum(unknown.values())
    print(f"status={'DIFFERS' if differs else 'OK'} unexplained differences in code={differs}")
    return 1 if differs else 0


if __name__ == "__main__":
    sys.exit(main())
