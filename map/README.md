# Map of the ROM

One directory per module of the European ROM (`AJRP`), as the module is placed in memory. The map holds addresses, sizes and digests, never a byte of the ROM.

| File | Written by | Schema |
| :--- | :--- | :--- |
| `<module>/facts.json` | `dqmj1-map facts`, never by hand | [`facts.schema.json`](../schema/facts.schema.json) |
| `status.json` | `dqmj1-map facts`, never by hand | [`status.schema.json`](../schema/status.schema.json) |
| `<module>/notes.json` | A person | [`notes.schema.json`](../schema/notes.schema.json) |

## Commands

```bash
cargo install --locked --path crates/dqmj1-map
dqmj1-map facts eur.nds map --jpn jpn.nds
dqmj1-map check map
dqmj1-map check map --rom eur.nds --jpn jpn.nds
```

`check map` runs without a ROM, in continuous integration too. It refuses a file that breaks its schema or is not written one entry per line, an unsorted list, two spans that overlap, a byte that belongs to nothing, a call that does not aim at the start of a function, a name used twice, a note on an address that holds nothing, and a status that nothing proves.

## Modules

The start code of each processor copies parts of its file elsewhere. Its parameters give the list of the copies: address, size, and size of the zeroed memory that follows.

| Module | Address | Content |
| :--- | :--- | :--- |
| `arm9` | `0x02000000` | Resident program |
| `arm9-itcm`, `arm9-dtcm` | `0x01ff8000`, `0x027e0000` | Copied by the ARM9 at start |
| `overlay0`, `overlay1`, `overlay2` | `0x02184b40` | Loaded in turn at the same address |
| `arm7` | `0x02380000` | Start code of the ARM7 |
| `arm7-wram` | `0x037f8000` | Copied by the ARM7 at start |

The ARM7 also copies 95,876 bytes to `0x027e0000`. The schema has no name for this module: `dqmj1-map facts` counts it and does not write it. A place in it has a null module.

## Fields of a function

| Field | Meaning |
| :--- | :--- |
| `size` | From the first instruction to the end of the last instruction or literal |
| `signature` | SHA-256 of the body, with the targets of calls and the literals that hold an address of a module set to zero |
| `calls` | Functions reached by a call, by a jump that leaves the function, or by falling through its end |
| `indirect_calls` | Address of each instruction that jumps to an unknown address |
| `reads` | Addresses loaded, passed on or stored as pointers, functions included |
| `writes` | Addresses stored to |
| `regions.jpn` | The function of the same module of the Japanese ROM with the same signature, when it is the only one in both ROMs and no call contradicts the pair |

A null module means that the module is not established: several overlays may hold the address, or it lies in the module without a name above. An overlay is named only when it alone covers the address, or when it alone starts a function there.

## Method

The search follows the control flow from the entry points in the header and in the overlay table. It adds the target of each direct call, of each jump through a literal, and of each jump table. Then it adds the functions that only a pointer leads to, and last those found between two functions. A function found in these two ways is kept when every path ends in a return or in a known function, every instruction exists on the processor, and no saved register is read before it is written.

A jump into the middle of a function does not split it. A call that never returns is recognised by the literals or the function that follow it. An epilogue that nothing reaches belongs to the function before it.

A span of `data` starts at an address that code or data refers to, and ends at the next one. Its end is not the proven size of an object. `unattributed` holds the rest: 2,040 bytes of the secure area, which contains two system calls among filler, and two-byte gaps that align Thumb functions.

## Status

`status.json` gives the status of each function and the revision of [playdqmj1-core](https://github.com/FantasmaGlad/playdqmj1-core) that `Cargo.lock` pins. Every function is `located`. `check` refuses a status that the map does not prove, and a revision other than the pinned one.

## Two independent checks

`crates/dqmj1-map/capstone/compare.py` compares the decoder with [capstone](https://www.capstone-engine.org) 5 on every word of every module, in both modes.

Ghidra finds the functions a second time, with its own analysis:

```bash
dqmj1-map images eur.nds images
analyzeHeadless . game -import images/arm9.bin \
  -loader BinaryLoader -loader-baseAddr 0x02000000 \
  -processor ARM:LE:32:v5t -scriptPath ghidra \
  -preScript LoadModules.java images \
  arm9 arm9-itcm arm9-dtcm overlay0 \
  -postScript ExportFunctions.java overlay0.txt
dqmj1-map compare eur.nds overlay0.txt
```

One run per overlay, and one for `arm7` at `0x02380000` with `arm7-wram` and `arm7-main`. `compare` takes the files of all runs and lists each difference with its cause and its address.

## References

Instruction set: ARM Architecture Reference Manual, DDI 0100. Memory of the console and system calls: [GBATEK](https://problemkaputt.de/gbatek.htm).
