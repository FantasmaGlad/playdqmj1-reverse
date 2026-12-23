# Map of the ROM

One directory per module of the European ROM (`AJRP`), as the module is placed in memory. The map holds addresses, sizes and digests, never a byte of the ROM.

| File | Written by | Schema |
| :--- | :--- | :--- |
| `<module>/facts.json` | `dqmj1-map facts`, never by hand | [`facts.schema.json`](../schema/facts.schema.json) |
| `status.json` | `dqmj1-map facts` or `status`, never by hand | [`status.schema.json`](../schema/status.schema.json) |
| `<module>/notes.json` | A person | [`notes.schema.json`](../schema/notes.schema.json) |

## Commands

```bash
cargo install --locked --path crates/dqmj1-map
dqmj1-map facts eur.nds map --jpn jpn.nds
dqmj1-map check map
dqmj1-map check map --rom eur.nds --jpn jpn.nds
dqmj1-map status map
```

`check map` runs without a ROM, in continuous integration too. It refuses a file that breaks its schema or is not written one entry per line, an unsorted list, two spans that overlap, a byte that belongs to nothing, two modules that share memory while both are loaded, a call that does not aim at the start of a function, a Japanese counterpart with another signature or size, a name used twice, a note on an address that holds nothing, and a status that nothing proves.

Without a ROM the check proves that the map is consistent, not that it is true. An invented digest or signature, a call or a write left out, a wrong mode, or two functions welded into one pass it. Only `--rom` refuses them, and only `--jpn` checks the counterparts again.

`status map` writes `status.json` again from the map alone, for example after an update of `Cargo.lock`. `facts` without `--jpn` refuses to replace a map that holds counterparts.

## Modules

The start code of each processor copies parts of its file elsewhere. Its parameters give the list of the copies: address, size, and size of the zeroed memory that follows.

| Module | Address | Content |
| :--- | :--- | :--- |
| `arm9` | `0x02000000` | Resident program |
| `arm9-itcm`, `arm9-dtcm` | `0x01ff8000`, `0x027e0000` | Copied by the ARM9 at start |
| `overlay0`, `overlay1`, `overlay2` | `0x02184b40` | Loaded in turn at the same address |
| `arm7` | `0x02380000` | Start code of the ARM7 |
| `arm7-wram`, `arm7-main` | `0x037f8000`, `0x027e0000` | Copied by the ARM7 at start |

## Fields of a function

| Field | Meaning |
| :--- | :--- |
| `size` | From the first instruction to the end of the last instruction or literal |
| `signature` | SHA-256 of the body, with the targets of calls and the literals that hold an address of a module set to zero |
| `calls` | Functions reached by a call, by a jump that leaves the function, or by falling through its end |
| `indirect_calls` | Address of each instruction that jumps to an unknown address |
| `reads` | Addresses loaded from, and pointers stored, returned or passed to a function, functions included |
| `writes` | Addresses stored to |
| `regions.jpn` | The function of the same module of the Japanese ROM with the same signature, when it is the only one in both ROMs and no call contradicts the pair |

A null module means that the module is not established: several overlays may hold the address. An overlay is named only when it alone covers the address, or when it alone starts a function there.

A load or a store with an index names the address its table starts from. A pointer left in r0 to r3 counts as passed when the called function, or one that it calls, reads the register before it sets it; a pointer in r0 counts as returned when a caller uses the result. An indirect call hides its target: every pointer left in r0 to r3 then counts as read. That concerns 110 pointers, and one address of `reads` rests on it alone: `0x02089364` in the function at `0x0203563c`.

## Method

The search follows the control flow from the entry points in the header and in the overlay table. It adds the target of each direct call, of each jump through a literal, and of each jump table. Then it adds the functions that only a pointer leads to, and last those found between two functions. A function found in these two ways is kept when every path ends in a return or in a known function, every instruction exists on the processor, and no saved register is read before it is written.

A jump into the middle of a function does not split it. A prologue that the code around it jumps over starts a function of its own. A call that never returns is recognised by the literals or the function that follow it. An epilogue that nothing reaches belongs to the function before it.

A span of `data` starts at an address that code or data refers to, and ends at the next one. Its end is not the proven size of an object. `unattributed` holds the bytes outside the functions that nothing refers to: 2,040 bytes of the secure area, which contains two system calls among filler, and two-byte gaps that align Thumb functions.

A function also holds bytes that its control flow does not reach: tables read by address arithmetic, epilogues after a jump, and padding. `dqmj1-map facts` counts them as `unreached`: 760 bytes in all.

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
