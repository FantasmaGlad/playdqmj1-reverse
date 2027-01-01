# Contributing

The rules are those of PlayDQMJ1: [FantasmaGlad/playdqmj1-client, CONTRIBUTING.md](https://github.com/FantasmaGlad/playdqmj1-client/blob/main/docs/CONTRIBUTING.md). Contributions are accepted under the [MIT license](../LICENSE). Vulnerabilities: [SECURITY.md](SECURITY.md).

## Build

```bash
cargo install --locked --git \
  https://github.com/FantasmaGlad/playdqmj1-reverse \
  dqmj1-extract dqmj1-inspect
dqmj1-extract tables game.nds tables
```

The last command writes the tables that [playdqmj1-server](https://github.com/FantasmaGlad/playdqmj1-server) reads. `--help` lists the others.

## Checks

```bash
cargo fmt --all --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo deny check
python3 -m unittest discover -s diff-harness/tests -t diff-harness
```

The last command needs Python 3.12 or later and the packages of the harness:

```bash
python3 -m venv ../harness-venv && . ../harness-venv/bin/activate
pip install --require-hashes -r diff-harness/requirements.txt
```

With a European ROM of your own, given by an absolute path, and the binutils for `arm-none-eabi`, the remaining tests run too, and the harness compares [playdqmj1-core](https://github.com/FantasmaGlad/playdqmj1-core) with the code of the game:

```bash
export PLAYDQMJ1_ROM_EUR=/roms/game.nds
cargo test --workspace --locked -- --include-ignored
python3 diff-harness/run.py /roms/game.nds
python3 diff-harness/run.py /roms/game.nds rules --case poison:3
python3 diff-harness/run.py /roms/game.nds --core ../playdqmj1-core
```

A change that narrows a known gap also updates its record in `diff-harness/harness/known.py` with the counts and digests the run prints.

## Scenes

A ROM built from the C is compared with the original on the short scenes of `scenes/library`. A scene is a script of keys and stylus that `scenes/run.py` plays on both ROMs. At each checkpoint `scenes/run.py` compares both screens, then the main memory, the fast memories of the ARM9 and the save. It counts the pictures that each ROM loses, too.

```bash
python3 scenes/run.py --help
python3 scenes/run.py protocol
python3 -m unittest discover -s scenes/tests -t scenes
```

The last command plays the real game too when `PLAYDQMJ1_ROM_EUR` is set, and then fails without the three variables below. The driver is an emulator that answers the orders that `protocol` describes, the starts are the directories of the saves and states that the scenes name by their sha256, and the built ROM has the listing of `dqmj1-link` beside it:

```bash
export PLAYDQMJ1_SCENE_DRIVER=/tools/driver
export PLAYDQMJ1_SCENE_STARTS=/roms/saves:/roms/states
export PLAYDQMJ1_SCENE_BUILT=/roms/built.nds
python3 scenes/run.py compare \
  scenes/library/battle-scout.json --built /roms/built.nds
```

`suite` compares every scene that it is given, or one share of them. Three commands side by side play the library, each with two emulators and less than 2 GiB of memory:

```bash
for share in 1/3 2/3 3/3; do
  python3 scenes/run.py suite scenes/library/*.json \
    --built /roms/built.nds --share $share > suite-${share%/3}.log &
done
wait
```

`wait` alone hides a failure: read the last line of each log, `scenes=<n> equal=<n> refused=0`.

1. A difference is a fault of the built ROM until the code of the game proves otherwise. Its place, its rule and its proof then enter `scenes/exclusions.json`.
2. A new scene starts without fingerprints: `record --json` gives those of `expected`, and refuses a checkpoint after which the game does not come to rest, as while it loads.
3. The counter of a function is set aside only past the fast code of the original, behind the relay that its entry goes through. Any other counter is refused.
4. Before a scene is played, each word that differs between the built ROM and the original is explained, or the ROM is refused. A function that is moved, a function left in place and a table keep the words of the original, but for the branches and addresses that follow what moved; one that still names an old place is refused too. `map/` gives the place and the size of each function. A function that is moved and not written is also refused when it reads or computes an address beside its own body from the program counter, or when it runs into the next function without a branch and that one does not move with it. A function that another one runs into, or reads that way, is neither replaced nor moved alone.
5. Free of that rule are the space that the listed functions gave up and the fast code past the original, because nothing but the C leads there. In the space given up, code that no function of the listing holds and no other code names is refused. The fast code past the original names too: it is followed from the start of each written function placed there, through its branches and calls, and a word that this code does not reach explains nothing. What it names counts in its own overlay, in the program and in the fast code, never in another overlay, and only at the start of a piece of code: an unconditional call elsewhere in that space is refused. A piece whose start is named explains the whole space given up around it, and a branch or a conditional call to its middle is not refused. A string or a table that follows a piece of code may be taken for a start. An unconditional ARM call that the C makes into the programs arrives at the start of a function, or is refused.
6. A word of the program that falls inside a moved function of an overlay, and not at its start, is read as a number: it stays, and `compare` lists its address. An address that starts a function in two overlays, one of them moved, is refused.
7. The main loop of the game, at `0x02000c2c`, ends each turn in `0x0203de34`: it waits there until the refreshes counted since its last turn reach the number that the game wants, two almost everywhere. When drawing is still left after that, it waits for one refresh more, at `0x0203de78`. `scenes/pace.json` gives both words and their proof. Each refresh above that number, that last one too, is a picture lost, as while the game loads. The turns of the two ROMs are compared one by one: the built ROM is `SLOWER` when one of its turns loses a picture more than the same turn of the original, even if it gains as many while the game loads. It is `UNPAIRED` when it ends another number of turns, or when one of its turns wants another number of refreshes.
8. The margin is the time left before the refresh that the loop waits for, once the work of the turn is done. It is negative without a loss when the work waits for a refresh itself, as on the island. A fall of the margin is told and refuses nothing: look at the turn that `compare` names.
9. The pictures lost and the margin are those of the emulator, and the counters of the functions take their share of the time.
10. A written function with a new entry has a counter. A fault of the C or of its linking that has no visible effect in the scene is not found.
11. The rule `sound` sets aside what the ARM7 alone writes, because it follows the cycles spent. With `watched`, the driver tells who writes there during the scene: one write of the ARM9 or of its DMA, on either ROM, or one write lost, and the place is compared until the end of the scene. An emulator watches one place at a time and keeps 4,096 writes. The two copies of the state of the sound driver receive too many for that between two checkpoints: they are not watched, only the scene that needs them sets them aside, and a fault of the C that writes there is not seen. The orders that the game gives to the sound, from `0x02078b60`, are compared.
12. The rule `dead` sets aside the words of a stack below the lower of the two pointers that the ROMs keep. A live word stays compared, where the rule `stack` only counts it.
13. The rule `frame` sets a word aside when both ROMs keep there an address of the main stack. Any other value is a difference. The text that it aims at is not compared: the function that held it has returned, and the characters drawn are in the pictures.
14. The rule `stream` judges the music read from the cartridge in blocks of 512 bytes. The alarm of the sound asks for a block at its own time, and the main thread of one ROM may rest just before it where the other rests just after. When the two players are one block apart, never more, each ROM is judged alone: its two buffers and its page hold the bytes of the cartridge at the position that its own player tells, and each word of `scenes/stream.json` follows that position. The clock of the kit may then have turned once more on the side that is ahead. One false byte or word, and everything is compared as it is. Two checkpoints in a row that are apart are a fault, and the second is compared: a music that starts late or stops is seen there, but not when the first is the last checkpoint of the scene. Only a stereo music of 8 bits in one part is judged, past its first 2,048 bytes; any other is compared.

## Map

`map/<module>/notes.json` is written by a person, `facts.json`, `flow.json`, `accesses.json` and `status.json` by a program. No byte of the ROM enters them. [flow.schema.json](../schema/flow.schema.json) says what each function of the ARM9 receives, leaves and never reaches, [accesses.schema.json](../schema/accesses.schema.json) the memory that it reaches.

```bash
cargo install --locked --path crates/dqmj1-map
dqmj1-map facts eur.nds map --jpn jpn.nds
dqmj1-map status map
dqmj1-map check map
dqmj1-map check map --rom eur.nds --jpn jpn.nds
```

`dqmj1-map accesses map <tree>` compares the structures of a decompiled tree, compiled with `-g` in `<tree>/debug`, with these accesses. `status=OK` proves nothing of the accesses that it counts as `untyped`, `unnamed` or `unfollowed`, nor of a name that is declared in no object. `skipping` counts the steps over several elements of an array: read them again, the size of the element may be false. A structure copied by words that take several fields at once is refused: excuse each of these accesses. The first form of `check` proves that the files agree with each other, the second that they agree with the ROMs: the second is required before the merge. [notes.schema.json](../schema/notes.schema.json) gives the fields of a note.

`python3 crates/dqmj1-map/capstone/compare.py <dqmj1-map> eur.nds` compares each instruction that `dqmj1-map decode` reads with capstone, installed from `proof/requirements.txt`. It fails when the two differ on the code of a function, but for the registers that capstone is known to omit.

1. A note gives the origin of a function, `game`, `sdk`, `library` or `unknown`, and its evidence. A doubt is `unknown`.
2. The evidence of a function of the game is one of the sentences of [proofs.rs](../crates/dqmj1-map/src/check/proofs.rs). `check` refuses any other, and any evidence that the map contradicts.
3. The evidence of a function of the kit or of a library names the product, a format of the kit, a register, a system call or a function outside the game. `check` judges it when it is one of those sentences. Any other passes `check`, unless it begins with "The table at", and is read before the merge.
4. A note says what the instructions show: its summary, inputs, outputs and random draws are read again in the code before the merge.
5. `check` does not see the registers, nor any memory outside the modules of the map, such as what the kit shares from `0x027ff000` on. "No data of the kit" covers only the addresses that `facts.json` gives to the function: a format of the kit read through a pointer passes. A function of the kit that lies among those of the game may pass too, unless it is longer than eight bytes and the map holds a second function with the same signature. Read the instructions before writing that a function lies between two functions of the game and reaches neither: the order of the code alone proves nothing. `check` does not see where a table ends either: its data runs up to the next address that the map cites. Two tables side by side, the second cited nowhere, make a single one, as at `overlay2 0x021ee244`, where pointers follow six small numbers. Read how the function that reads the table bounds its index before citing a word of it.
6. `check` refuses a note that places its function between two functions of the game when one that lies between them too is noted `sdk`, `library` or `unknown`, and between two functions of the kit when one is noted `game`. It accepts a function without a note between two of the game, on which 15 notes rest, or between two of the kit, on which none rests, and a function noted `unknown` between two of the kit, on which one note rests, `arm9_0200093c`, beside the start code. Read these functions too.
7. A variable of the kit read by a function does not prove the kit when a header of the kit may give access to it, and a function that calls only the kit is not proven to be of the game. Both stay without origin until another proof is found.

## Proof

`proof/run.py` compares each function of a tree of the game in C with its original code. `--help` lists every command.

```bash
python3 -m venv ../proof-venv && . ../proof-venv/bin/activate
pip install --require-hashes -r proof/requirements.txt
python3 proof/run.py check --tree ../playdqmj1-decomp
python3 -m unittest discover -s proof/tests -t proof
```

The tests need `make` and `gcc` for `arm-none-eabi`, and are skipped without them, except in the CI. No test needs the ROM. The CI runs them in the parts of `proof/tests/shares.py`, and `PYTHONPATH=proof python3 -m tests.shares 1` runs the first. A new test goes into one part.

With a ROM of your own and a folder of states, `prove` runs both. `equal` holds for the cases it played, and it never sees these faults:

1. A type or a sign that is false both in the C and in its prototype.
2. The cost in cycles, an interruption, and what a write to the hardware does. Only the order, the size and the value of these writes are compared.
3. A sum that the C adds without a comparison, as `v += v >> 3 & v >> 9 & v >> 28 & 1`, when it is zero for every value played. Read every such expression of the C against the instructions.
4. A value inside an outcome that is seen: each side of `v > 500` is played, not each `v`. The integers written in the C, its helpers, macros and enumerations are drawn with their neighbours, and those of 64 bits, `double` included, are drawn whole. They are drawn, not all played in every field. The cases that unite the most rare outcomes are kept and crossed, which reaches more of these unions and promises none. A value computed before some guards, then stored behind several rare equalities, may never be compared, even through pointers: an original that keeps `g->state == 31 && g->turns == 9` and stores it behind `h->id == 156 && g->hp == 999` was told `equal` to a C that stores zero there. A field of a row that is found by its rank in a table, as `fighters[caster].state`, is reached less often still, for two cases that name different rows do not unite their equalities. Read each condition of the original in the C. `strict` plays four seeds of 2,000 cases, and of 10,000 at most while an outcome is missing: too few to rely on that.
5. A constant that the C reads from one of its tables and then shifts by a register: each entry is seen, not each bit of each entry. Every mode then plays each entry with every rank from 0 to 31, in 2,048 cases at most per seed, when a register, a field or an answer holds the rank as it is. An entry that no seed of the mode compares at every rank that it can set is left: the cases or the work ran out, no value holds the rank as it is, no case runs the shift, or a rank seen there with another entry is never seen with this one, because another field keeps it away. The ranks are then turned again from a case that has passed this field. A seed that never saw a rank with any entry says nothing of it, and lifts no entry that another seed leaves. `prove` counts such an entry under `unswept` and names it, and the function is `PARTIAL` until a line gives the reason, as told below. A rank that comes from a computation, as a quotient, is only drawn: its entry is left unless one seed has compared it at the 32 ranks. A mask of more than eight bits that is one bit too wide or too narrow, on an argument or an answer, or after a division, may go unseen too when the value went through a computation or comes from two paths: no case aims at its neighbours then.
6. A constant, a rounding or an order in a computation in `float` or `double`, when it changes no result for the values played. The divisions, conversions, operations and comparisons that the compiler calls by itself run for real on both sides, because it swaps their operands and drops some of their calls: only what the function does with their results is compared.

A comparison, a condition, a carry, a sign and a jump of the C are followed: each outcome is seen or named. So is each entry of a table of the C, up to the bound that guards every way to the access, or else up to the end of the table. The other bytes of the table are named when they are never read.

Each rank of a constant that a register shifts, in the C and in the original, is an outcome `bit-14` when it changes the answer or stands beside a rank that does. So are, in the C, the equality of a comparison of order, `equal`, each bit that a mask of eight bits at most picks alone, `mask-6`, when it is compared with zero, or, for some masks whose bits are apart, with the whole mask, each bit that a wider mask picks alone in an argument, an answer or a value of the memory that can hold it, and each mix of the bits that a wider mask leaves out, `same-1`, or its two ends beyond three bits. The bit just above a wider mask and the one just below are drawn in such a value.

When a value loses its high bits before an equality, a switch, a test of bits or a shift, in the C or in the original, `above-0` asks for a case where the comparison holds although a lost bit was set and is no copy of the sign. An odd number, `above-1`, asks for the other side of a test of bits. The bits are lost by a shift, a mask, or a narrow store read back. Such a store is followed on the stack, and elsewhere from the same register and offset, or the same fixed address: a call, a new value of the register, or a store that may reach the place ends that, and a value read back through another register or an index is only drawn. A narrow load counts as soon as the other side is seen to load the same address wider. A sum, a field or an argument that cannot hold such a bit asks for nothing. A subtraction and one comparison that stand for several neighbouring equalities, as `k == 337 || k == 338` compiles to, ask for the same. A cut before any other comparison of order, or whose result goes through a product, is not followed: high bits are only drawn there. Nor is a cut kept in an array of the stack, or in a structure whose address goes to a helper, nor a shift to the left of less than eight bits: `mutants` widens the narrow types of the first two and names those that no case tells apart, and nothing sees the third. When more than eight cuts meet in one value, the others are not followed, and an `above-` that no case reaches says so.

A loop with a condition in its body proves its bound only when that condition was seen both ways in the last turn, the one after which the bound ends the loop. `last-0` asks for the condition taken in that turn, `last-1` for the condition passed, and the next two numbers ask the same of the loop around it. It is asked when the loop was seen to run more than eight turns, or a number of turns that changes. A loop whose counter is not moved by one constant step, or that has several bounds, asks for nothing.

A value that either side loads from constant data before a comparison is drawn with its neighbours. `row-3` is the fourth address that one instruction loads there, when no case saw its comparison at equality. Twenty are named for the original, then their number.

A loop of more than 200,000 instructions is played eight times further in the original. When it ends there, the whole case is compared. Otherwise `compared in part` counts the case, with those cut at an undefined value, and only the outcomes of the part that was compared count.

A verdict never depends on the speed of the machine. A seed ends with its cases, or with its work: the reads and writes of memory that both sides made, and 100 more per case. The plan kept with a result says how much is allowed. In `simulated` and `strict`, a seed that spends it before its cases is `SHORT`. A planted fault ends in the same way, and the work of a function in `mutants` counts every step of its widths. With real callees, 30 million are allowed, and up to eight times more while fewer than 500 cases are valid, so that a long function gets what its cases cost. `--seconds` counts 125,000 of this work for a second, whatever the clock says. The replay of `strict` after every call has 12.5 million of its own in each seed, and the function is `SHORT` without it.

`--within` is a clock. It stops the command, and what is left is `WAITING`, never judged. A report says in `halted` what stopped it, `clock`, `signal`, `seeds` or `faults`, and in `left` which seeds or ranks are left, or `widths` when every rank is answered and the widths are not. A compiler that is stopped from outside, never ends, or fails without the line of an error, as on a full disk, makes no fault that does not compile: what is left is `WAITING`. A seed that ran out of its budget says `work` or `cases` there.

Each finished seed is kept under `build/proof/results/<module>/` as `<address>.<mode>.part-<seed>.json`, until the whole result is written. The same command goes on from there, and a seed that was stopped starts again. `prove --seeds 2,3` plays only these seeds of the plan, and `mutants --faults 0:20` only these ranks of the draw, kept as `<address>.faults.part-0-20.json`. Files of several machines can be put together in one folder: the command concludes without playing once all are there. The faults of a form are drawn after the others are answered, so `left` names them in a second turn. The widths are judged one step after another once every rank is answered, by any command: each step is kept as an answer is, and never played again. A file that is damaged, or of another code, plan, state or map, is named, ignored and played again. The answers of `mutants` fall with any `*` line of `domains.txt` and any `unset` line, whether this function needs it or not. Its digest finds damage, not a forgery: take these files only from machines you trust.

A callee with a variable number of arguments is taken for `print_text`: the last argument that its prototype names is the format, and each conversion asks for the words that the game reads, `*` included, two for `%llu` or `%f`. Both sides give the same format and the same words. A text of the stack given to `%s` is compared by its first 64 bytes, and nothing tells of a difference further on. A case is discarded by name when the format holds a conversion that the game does not know, `%n` included, never ends, or was built on the stack. An argument after those that the format asks for is not seen, and the game never reads it. A format of the memory, as `print_text(text, record->name)`, is also played as `%d` and `%d%d`, whatever the state holds there, so that a forgotten argument is seen; past the four registers, such a case is discarded. With real callees, a case where such a format asks for a word is discarded, then played again with an empty format: the words are compared by the two other modes alone.

A line of `rom/eur/domains.txt` bounds what a field of the memory holds, as `<function or *> <base or @pointer> <step> <count> <offset> <length>`, then one of two forms and its reason. `<maximum> [mask]` bounds each byte alone. `whole <maximum> [or <value>]` bounds the field as one number of 1, 2 or 4 bytes, the lowest byte first, and admits one value above the maximum:

```text
* 0x02100000 2 40 0 2 whole 351 : the species stop there
* 0x02100080 4 8 2 2 whole 319 or 0xffff : a skill, or none
```

A value beyond the line is brought back under it in every mode, whichever bytes were drawn or written by a callee, and the state that breaks the line makes it false.

A line `rows <function> <base or @pointer> <step> <count>` of `rom/eur/ranges.txt`, then `within <min> <max>` when its first argument is bounded, and `or-null` when the callee may give zero, says that a callee gives the address of a row of a table:

```text
rows species_of @0x0216b764 0x88 352 within 0 351 : a row per species
```

With simulated callees, its answer is then a row of the table that the state has loaded, and a state without the table refuses the function. The line is never believed: `prove`, `mutants` and `shrink` play the original callee 1,000 times in their state, and `check --states` in every state that has loaded the table. One answer that is no row, or a zero that the line does not say, refuses it. The arguments are drawn within their types, the `parameter` lines and `within`, and the memory stays that of the state. The line serves the callees that the C names. One that is reached only through a pointer or a table of the game still answers any number: `prove`, `mutants` and `shrink` do not play its line for that caller, and `check --states` does.

A case where a pointer that was drawn leads either side to the hardware is discarded as `pointer to nothing`. The case is played again with each drawn word that lies near the hardware moved by four bytes: when the first access that changes moves by four bytes too, it came from such a word. Any other access to the hardware is compared.

When a case shows a difference, the original is played again with its stack 8, 176 then 520 bytes lower. When it then differs from itself at an event before the one of the difference, whatever the difference is, or in all that is apart at this event, the case is discarded as `the original depends on where its stack lies`: a pointer that was drawn made a function of the game write an address of the stack as a value. A difference that comes before the original differs from itself is kept, and so is one in another argument, another byte or another answer than those that move with the stack. `moved` counts these cases. They prove nothing: the function is `PARTIAL` when there is more than one for a thousand valid cases, or when an outcome of the original is seen only there.

With real callees, nothing is named: the two other modes are needed.

`mutants` plants faults drawn among all the places of a function, one place in ten, ten at least and sixty at most, then every fault of these forms: an end of a loop moved by one, `<` for `<=` and the like, a conversion removed, and one entry of each table replaced. A fault that compiles to the same code is counted and not planted. At most 120 of these forms are planted, the widths below first, and the rest is counted as `not drawn`. A width beyond the 120 makes the function `PARTIAL`. A fault that no mode refuses makes it `PARTIAL` too and is named with its line. A difference that the C without the fault shows in the same case refuses nothing, in any mode, for the widths too.

A width is a place where the C can lose high bits: a local variable, a parameter or a result of a `static` helper, a field of a structure or an element of an array of the stack, a field of bits, a conversion, or a written mask that keeps the low 8 to 16 bits, its value written or named by a macro or an enumeration. The fields are those of each structure with a tag that the C holds by value, and of those that it holds by value in turn, in every file. The layout of a structure is a contract, and its fields are left out, only when a call or a copy proves it: the structure, its address or a pointer to it goes to a function of the game, or it is copied from or to the memory of the game. That proof holds for the type and not for one variable: a structure of the game that the same function also holds as scratch keeps its narrow fields there too, and a cut in them is read by eye. A size that it must have proves nothing. An array is widened with the pointer of the `static` helper that receives it, and the result or a parameter of a helper that is given to a pointer with each pointer of its type. The width is refused only when neither the signed nor the unsigned type of 32 bits passes: a change of sign alone proves nothing. Two cuts of one value hide each other, so the widths are then judged together:

1. Every width that no case refuses is widened at once. When a case refuses the whole, halves are tried until no other width can be added. Each of these steps plays a short plan, since one case is enough to refuse: 2,000 cases, and a twelfth of the work of any other fault. The set that is left plays the plan of any other fault when a width of it would be named. The case that refuses it is then played first in each step, and the search goes on until the whole plan refuses nothing.
2. The C with all of them widened is compiled again with the narrow conversion written back at each place that writes the value. When the code is the same, the compiler has proved that the value already fits, and the width is set aside. This is tried for a result, a parameter, a variable and a field only when each mention of its name is a plain assignment or a read that is known here. A compound assignment, a write between parentheses, an address, an array without its index, or a macro that names it, takes it or calls the helper ends the proof: the width is then judged like any other, and named when no case refuses it.
3. When what is left gives the code of the C, nothing is cut. Otherwise each width without which the code would differ is named, and the function is `PARTIAL`. Those named together carry the same digits.
4. A width that does not compile is named as well, unless a prototype of the game fixes it, because its address goes to a callee of the game, or unless the value is proved to fit. For that proof, each place that writes the value compares it with its narrow form and stops the program when they differ, with every other width widened: when the code is the same, the compiler has proved that they never do.

No list of forms is complete, so the C is last compiled with every type of 32 bits, those of the game included, and without its masks. This program is only read, never run. Any instruction that still keeps 8 to 16 low bits, by shifts, a mask, a product of halves, a narrow load or the stack read back, is named with its line: `16 bits are kept by no type and no mask that is known here`. It may be right, as a remainder by 65536 that the original has too: read it against the instructions. A cut that a type makes is gone from this program, so it cannot name one.

The types are counted for that reason. Each narrow type that the function, its helpers and the structures they hold by value spell, by a macro or a `typedef` too and at each use, is either widened as above or known by one of these rules:

1. It belongs to the prototype of the proved function, or to a structure whose layout is a contract.
2. It is what a pointer aims at, in a declaration where every name is a pointer. In a macro, the pointer must be a fixed address.
3. It stands in `sizeof`, or it is the type of constant data.
4. It is `bool`, which keeps one bit. The cut shows only when a value above one was played: read by eye what a `bool` receives when it is neither a comparison nor another `bool`.

Any other is named with its line, `a narrow type that no rule knows here`, and the function is `PARTIAL`. So are an attribute and a reserved word that are not known to leave the width alone, as `typeof` or `__auto_type`. An object of the stack whose address, or whose array, is converted, kept in a pointer of another type or given to a `static` helper that declares another type is named too: `an object of the stack is seen through another type`. A pointer to the memory of the game is not. No line excuses these: write the type in a form that is widened. Only `mutants` names these cuts: `prove` may say `equal` to them in its three modes, with any number of seeds.

The bench reads the C that `make check` admits in `playdqmj1-decomp`. Another way to write is named when the bench sees it, and what these lists do not show is still to be read by eye. An address that an initializer list keeps, an object of a structure type without a tag and an output of `__asm__` between two parentheses are not followed.

Three cuts are read by eye: the type that the proved function returns or takes, which is its contract; one of less than 8 bits or of more than 16; and one made in a function of another object, which is proved with its own. Look for the value that tells a survivor apart. When there is none, the line `mutant <function> <16 digits>` goes to `rom/eur/justified.txt` with its reason. It falls when the code of the function changes.

A function has nothing to plant when no form finds a place that compiles and its body, helpers included, is only a `return` of fields, elements and variables, as `return maps[rank];`. It is then `equal` with a note. Any other token there, a macro, an enumeration or a call included, is a place that the forms forgot: the function is `SHORT`, and the token is named with its line. One case escapes this: a function that compiles to moves of registers alone, without a number, as `return ~x;`, is `equal` with a note that tells its instructions and does not name the token.

In `simulated`, a write of the original that a compared case runs and that never changes the memory is `PARTIAL`, until a line `silent` explains it. `strict` and `real` do not name it, and refuse the line when they see the write change the memory. One that no case runs is named by the outcome or the instruction never seen, and the line of an impossible side is enough for it. That it only puts back the value already there was seen in the cases played, and proves nothing of the others. Look for the case where it changes the memory. When the instructions prove that none exists, as for a field set twice to zero with no call between the two writes, copy the line `<function> 0x<address> silent` that `prove` gives to `rom/eur/infeasible.txt` with its reason. It is refused when the address is no write to the memory, or when a compared case sees the write change it. For an instruction that writes several words, the line stands for all of them, and falls as soon as one changes.

What is never seen is `PARTIAL`, with a line `ours <function> <16 digits> <place> <outcome>`. An outcome `byte-30-39` names bytes of a table, `stack-index` an access that is not followed, in the function that holds the array or in a helper that receives its address. Look for a value that reaches it first. When the instructions prove that none does, or for `stack-index` that each entry is right, copy the line to `rom/eur/justified.txt` with its reason. The digits are those of the program: the line is refused once the program changes, and when the outcome is seen or follows from another line. For a rank of the original, the line goes to `rom/eur/infeasible.txt`, as `<function> 0x<address> bit-14`, `above-0`, `last-0` or `row-0`.

The outcome `unswept:<entry>` names an entry of a table that is not compared at every rank, as `ours picks <16 digits> picks+0x1c unswept:masks.0+0x4`, and `unswept` alone every entry that this place reads. Compare the entry with the original, bit by bit, then copy the line that `prove` gives to `rom/eur/justified.txt` with its reason. It excuses nothing else, in any mode. It is refused once the program changes, when the place or the entry does not exist, and when `simulated` leaves nothing there. `strict` and `real` play other cases, and do not refuse a line that they do without.

`check` refuses a function whose map says that it reads a register from `r4` on before writing it. The map follows every path, even one that no case takes. `prove` follows these registers in the original, in every valid case, and in the others up to where they are compared: a read before the write is refused with its case, whatever the value does afterwards. Once `simulated` is `equal` and no case reads them, `prove` counts them as cleared and `check` turns the refusal into a note. A callee that is not written in C keeps its refusal.

When the game does read a value that nobody wrote, the line `unset <function> r9` goes to `rom/eur/justified.txt` with its reason. For a word of the stack it is `unset <function> stack-28`, counted in bytes under the stack pointer at the entry of the function, and the counts of `prove` name it when a case is discarded for it. Every case is then compared up to that read, before the instruction runs, and in full when it does not read the value. An outcome that only follows the read is never seen, and takes its own line. The line of a register is refused unless the map says that it is read before being written, and any line of the function that no case needs makes it `PARTIAL`. With real callees, the line of a callee counts too: it is then the caller that leaves the value, and the two sides leave different ones. The line of a callee that is not written in C rests on its reason alone. `unset <function> r2` says that a call gives no word to a format of the memory, although the register holds a value there. An outcome of the C seen only in a case cut by such a line is reached and named under `undefined`, even past the read.

A case where the original reads a value that nobody wrote, or never leaves a loop, is compared up to there: its calls, its draws, its writes and what the memory holds between them. In a loop without end, each byte of one side goes through the values of the other, followed up to eight times further. A byte that no longer changes on either side may skip values in the C, never add one, and ends on the same: the compiler drops a write that another one covers before any call. Nothing after that is compared, and the case never counts among those that a verdict needs. At an undefined value, the C only has to go through the state where the original stops, with the same calls before it and the same memory: what it does next, a fault included, is no difference. A C that stops before that state is refused. When the C then stops at an undefined value itself, it must stop in that same state: a write or a call that it adds before the read is refused. Only the `unset` line of a register lifts that, for the original alone obeys it and the C runs past the place. An outcome seen only in such cases is reached, and the report names it under `undefined` or `endless`: read by eye what follows it. `record` writes how many there are, beside `infeasible`. Three limits remain, beside the number of calls told below:

1. When the C reads no undefined value where the original does, its own outcomes are not counted, and a write added to the C after that point is not seen.
2. An undefined value inside or above a buffer given to a callee is a missing `buffer` line, and the case is discarded.
3. After a few loops without end, a seed stops each one after 2,000 instructions and discards it, unless it shows something new. The first, second, fourth, eighth and so on still run to the end, and a case that then ends lifts this limit.

With real callees, the C starts at the depth that gives its first callee the same stack as in the original. An address of the stack kept in memory is compared by its place in the frame of the callee that wrote it, or by the word it aims at when it lies in the frame of the function. Any other value is compared as it is. A byte that held such an address at the last call or write to the hardware, and that was written since, is compared even when it keeps its value: a zero over the address shows on both sides, whatever its low byte was.

The game puts a thread away with one instruction, `stm r1, {r0-lr}` at `0x020076f8`. The words of `r4` to `r11` that it writes belong to the callers, and each compiler chooses what they hold: they are not compared. Its other words are, and so is any other write to the same place.

A call through a register compares what the map says that its target reads, and what it doubts too. When the original loads its target from one word, or from a table by a rank of one byte or under a mask, and no function of the map writes a word that this rank can reach, all its targets are known. Only the arguments that one of them reads, or hands on, are then compared, and no case changes these words. Where the targets are not known, a function whose only instruction is `bx lr` is compared without arguments, unless the map says that it reads one, or the caller uses the register that comes back. A jump `bx rN` that ends the function is not looked at so: its targets are never known, even through a constant table, and a target whose only instruction is `bx lr` is compared there without arguments although its register comes back as the answer. Only real callees show a wrong argument given to such a target.

A callee that is simulated gives twelve answers, then the same again. Once a function has asked twice from one place, or more than twelve times, long runs of one answer are drawn, broken by another answer at any call that a case has reached. A function that makes more calls than the greater of 32 and twice its places of call is followed further, up to 4,096 calls, in four cases per seed only.

`RULES` in `proof/bench/keys.py` numbers what a verdict means. Under 9, a write of the original that no case sees change the memory is `PARTIAL` until a `silent` line gives the reason, and a case cut at an undefined value shows no difference once the C has gone through the calls, the writes and the memory of the original there, unless the C stops further on at an undefined value of its own that no `unset` line of a register explains. Under 8, each entry of a table of the C is shifted by each rank, within the cases told above. A case is discarded when a drawn pointer reaches the hardware, or when only the place of the stack tells the two sides apart. The targets of a constant table are known, a `rows` line bounds an answer, each byte of a loop without end is settled, and a seed ends with its work, never with the clock. Under 7, the rare outcomes are also played together. Under 6, a case counts up to an undefined value or a loop without end, the floating-point functions run for real, a register read early is judged by what the cases do, an answer may come after the twelfth call, and a value cut before an equality is played with a lost bit set. A proof made under 8 is made again.
