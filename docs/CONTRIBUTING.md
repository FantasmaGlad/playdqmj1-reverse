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

With a European ROM of your own, given by an absolute path, the remaining tests run too, and the harness compares [playdqmj1-core](https://github.com/FantasmaGlad/playdqmj1-core) with the code of the game:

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
5. Free of that rule are the space that the listed functions gave up and the fast code past the original, because nothing but the C leads there. In the space given up, code that no function of the listing holds and no other code names is refused. An unconditional ARM call that the C makes into the programs arrives at the start of a function, or is refused.
6. A word of the program that falls inside a moved function of an overlay, and not at its start, is read as a number: it stays, and `compare` lists its address. An address that starts a function in two overlays, one of them moved, is refused.
7. The main loop of the game, at `0x02000c2c`, ends each turn in `0x0203de34`: it waits there until the refreshes counted since its last turn reach the number that the game wants, two almost everywhere. When drawing is still left after that, it waits for one refresh more, at `0x0203de78`. `scenes/pace.json` gives both words and their proof. Each refresh above that number, that last one too, is a picture lost, as while the game loads. The turns of the two ROMs are compared one by one: the built ROM is `SLOWER` when one of its turns loses a picture more than the same turn of the original, even if it gains as many while the game loads. It is `UNPAIRED` when it ends another number of turns, or when one of its turns wants another number of refreshes.
8. The margin is the time left before the refresh that the loop waits for, once the work of the turn is done. It is negative without a loss when the work waits for a refresh itself, as on the island. A fall of the margin is told and refuses nothing: look at the turn that `compare` names.
9. The pictures lost and the margin are those of the emulator, and the counters of the functions take their share of the time.
10. A written function with a new entry has a counter. A fault of the C or of its linking that has no visible effect in the scene is not found.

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

The tests need `make` and `gcc` for `arm-none-eabi`, and are skipped without them, except in the CI. No test needs the ROM.

With a ROM of your own and a folder of states, `prove` runs both. `equal` holds for the cases it played, and it never sees these faults:

1. A null pointer that the C tests and the original does not: null is only given to a function whose original tests it. Read each such guard against the instructions.
2. A type or a sign that is false both in the C and in its prototype.
3. The cost in cycles, an interruption, and what a write to the hardware does. Only the order, the size and the value of these writes are compared.
4. A case that the C adds on a constant that the original does not hold, as `if (skill == 0x1f5)`: the values played come from the original. Look for each constant of the C in the instructions.

## Batches

`batches/run.py` cuts the game into groups of consecutive functions, and prepares for each group a folder with the tree of the game in C and one page per function. `--help` lists every command.

```bash
dqmj1-map images eur.nds images
export PLAYDQMJ1_IMAGES=$PWD/images
python3 batches/run.py batches
python3 batches/run.py batch pilot --at pilot --tree ../playdqmj1-decomp
```

`batch --resume` proves the group again and exits with status 0 only when every function of the group is judged and equal: with `--only`, the functions left aside are named. Functions without origin that enter no group are counted by module, with the functions of the groups that call them. The tests need `make`, `binutils` and `gcc` for `arm-none-eabi`, and are skipped without them, except in the CI:

```bash
python3 -m unittest discover -s batches/tests -t batches
```
