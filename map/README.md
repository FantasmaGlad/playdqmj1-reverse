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

`check map` runs without a ROM, in continuous integration too. It refuses a file that breaks its schema or is not written one entry per line, an unsorted list, two spans that overlap, a byte that belongs to nothing, two modules that share memory while both are loaded, a call that does not aim at the start of a function, a Japanese counterpart with another signature or size, a name used twice, a note on an address that holds nothing, a function that calls the game without being of it, a note whose evidence the map contradicts, and a status that nothing proves.

Without a ROM the check proves that the map is consistent, not that it is true. An invented digest or signature, a call or a write left out, a wrong mode, or two functions welded into one pass it. So does a note that names the wrong file, text or entry of a table. Only `--rom` refuses them, and only `--jpn` checks the counterparts again.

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

### Tables

An access at a known offset from a literal names the exact address. When the offset is unknown, it names the table: the address held by the literal. The analysis keeps the table through additions, subtractions, `mla`, `orr`, `bic`, moves, write-back, conditional instructions, branches and loops. When a base may lie in two tables, both are named. An access with an index register names the address that its base register holds. A literal below `0x01ff8000` or from `0x10000000` up is taken as a number. A literal may point inside a larger table, so a search for the functions that write a table covers its whole range, not its first address only.

A table that a function only stores to is not in its `reads`. An address that the function only compares, or whose use is not established, is in `reads`: 28 addresses.

### Bases that are not followed

`reads` and `writes` are incomplete. A function that reaches a table through one of the bases below does not name the table. `dqmj1-map facts` counts these accesses for each module; an access whose base may come from two of these places counts in both.

| Name in `facts` | Origin of the base | Loads | Stores |
| :--- | :--- | ---: | ---: |
| `through_argument` | A register set by the caller | 10,443 | 6,610 |
| `through_stack` | A word reloaded from the stack, fifth argument included | 1,106 | 601 |
| `through_memory` | A pointer loaded from memory | 6,825 | 4,003 |
| `through_result` | The result of a call | 3,873 | 2,109 |
| `through_other` | Any other computation, or a register the caller left | 1,023 | 589 |

An access is not counted when one of its possible bases is a known table. Accesses to the stack itself are not counted. The four `swp` and `swpb` instructions, whose base is an argument, are neither recorded nor counted.

### Pointers passed and returned

A pointer left in r0 to r3 counts as passed when the called function, or one that it calls, reads the register before it sets it. An indirect call hides its target: every pointer left in r0 to r3 then counts as read. That concerns 122 pointers, and 68 addresses of `reads` rest on an indirect call alone.

A pointer in r0 counts as returned when a caller uses the result. A function whose callers are not all known is assumed to return r0: an entry point, a function whose address is stored somewhere, one found by its place between two others, and one of several overlays that a call may reach. For the functions that only a pointer or their place leads to, 350 addresses of `reads` rest on a return alone, 124 of them addresses that the function also stores to.

## Method

The search follows the control flow from the entry points in the header and in the overlay table. It adds the target of each direct call, of each jump through a literal, and of each jump table. Then it adds the functions that only a pointer leads to, and last those found between two functions. A function found in these two ways is kept when every path ends in a return or in a known function, every instruction exists on the processor, and no saved register is read before it is written.

A jump into the middle of a function does not split it. A prologue that the code around it jumps over starts a function of its own. A call that never returns is recognised by the literals or the function that follow it. An epilogue that nothing reaches belongs to the function before it.

A span of `data` starts at an address that code or data refers to, and ends at the next one. Its end is not the proven size of an object. `unattributed` holds the bytes outside the functions that nothing refers to: 2,040 bytes of the secure area, which contains two system calls among filler, and two-byte gaps that align Thumb functions.

A function also holds bytes that its control flow does not reach: tables read by address arithmetic, epilogues after a jump, and padding. `dqmj1-map facts` counts them as `unreached`: 760 bytes in all.

## Origin

A note gives the origin of a function, `game`, `sdk`, `library` or `unknown`, and its evidence. A function without a note is of unknown origin. Only a function of the game receives pseudocode, so a doubt is written `unknown`.

The method rests on one fact of linking: a kit or a library is compiled before the game, so none of its functions calls the game or reaches its variables by name. The map confirms it: from the two sets of starting points below, the callers of the game and the callees of the kit never meet.

| Origin | Evidence, from the strongest |
| :--- | :--- |
| `game` | It names a file of the cartridge, or the test bench compares it with the rules of the game |
| `game` | It calls a function of the game, or one of the three functions of `overlay0` that run the event scripts calls it |
| `game` | It uses data that only functions of the game reach |
| `game` | A table that a function of the game reads holds its address, or a function of the game takes it |
| `game` | It lies between two functions of the game, with seven functions at most between them, as below |
| `sdk`, `library` | It names its product or its source file, reads the file formats of the kit, or reaches a register, the system control coprocessor or a system call |
| `sdk`, `library` | A function outside the game calls it, or shares with it a variable that the game does not reach |
| `sdk`, `library` | It lies between two functions of the same kit, with twelve functions at most between them |

A function placed by its neighbours reaches no register. It shares no data with a function that is not of the game, a function without a note included. When its body is longer than eight bytes, the image holds that body once. Two notes of `overlay0` name an exception, the table of sines at `0x02068978`: functions of unknown origin read it, and so do functions that call the game.

A register alone proves nothing inside the ranges of the game, which reaches some directly. The variables of each part follow the order of its code, which separates the data of the game from those of the kit.

Closed layers stay `unknown` when nothing in them names the game: the wireless and the backup memory, which resemble samples of the kit, and the display layers. So do the functions of `overlay2` that belong to one of several online libraries, without a sign of which.

One function calls the game without being of it: the start code, `arm9` `0x02000800`. It comes with the kit or with the compiler, which leave the main function for the game to define. `check map` accepts this call as long as the origin of the start code is `unknown`.

### Evidence that is checked

The evidence of a function of the game is one of the sentences that `check map` knows, in [`proofs.rs`](../crates/dqmj1-map/src/check/proofs.rs). Any other sentence is refused for that origin.

| Checked | With |
| :--- | :--- |
| Each address that the evidence cites is in the map, at the start of a function or outside the functions | `check map` |
| The calls, the shared data, the order of the functions and the origin of each function that the evidence cites | `check map` |
| No note is proven by itself through the notes that it cites | `check map` |
| A name that ends with a number is that of the entry of the table that the summary cites | `check map` |
| The entry of a table holds the address of the function, and a cited text names a file of the cartridge | `check map --rom` |
| The field `core` names a file and an item of the pinned core | `cargo test` |
| The field `bench` names a bench and a case that exist | The tests of `diff-harness` |

Nothing checks the summaries, `inputs`, `outputs` and `draws`, nor the registers, the system calls, the file formats and the script record that some evidence cites. A person reads them again in the code.

## Raw pseudocode

`ghidra/ExportPseudocode.java` decompiles every function of the modules it is given into one local file per module. `dqmj1-map pseudocode` then writes one file per function of the game, without comments, strings or readable characters. Each word of the file is in the closed list of [`vocabulary.rs`](../crates/dqmj1-map/src/pseudocode/vocabulary.rs), which a label made from a text is not:

```bash
analyzeHeadless . game -import images/arm9.bin \
  -loader BinaryLoader -loader-baseAddr 0x02000000 \
  -processor ARM:LE:32:v5t -scriptPath ghidra \
  -preScript LoadModules.java images \
  arm9 arm9-itcm arm9-dtcm overlay0 \
  -postScript ExportPseudocode.java \
  map raw arm9 overlay0 &&
dqmj1-map pseudocode map code \
  raw/arm9.txt raw/overlay0.txt
```

`arm9` is exported beside `overlay0`, because `arm9` `0x0200e774` ends with a jump into it. The functions of `overlay2` that nine functions of `arm9` call are then written `func_0x` followed by their address. `overlay1` and `overlay2` each need a run of their own.

`pseudocode` writes nothing when it refuses an export. It refuses a directory `code/<module>` that is not empty, so that no file of a former export stays, a module without a function of the game, a file that is cut or made with another map, and a function of the game that Ghidra did not decompile, that runs into code that is not loaded, that holds a table of values, a word or a character outside the list, or whose pseudocode is not that of one function at its address. A file that it cannot write ends it with the exit status 1, and the next export refuses the directory it left. `analyzeHeadless` ends with 0 when a script throws an exception, so `ExportPseudocode.java` ends with an error that gives it the exit status 1.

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
