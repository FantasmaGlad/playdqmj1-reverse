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
3. The evidence of a function of the kit or of a library names the product, a format of the kit, a register, a system call or a function outside the game. `check` judges it when it is one of those sentences. Any other passes `check`, and is read before the merge.
4. A note says what the instructions show: its summary, inputs, outputs and random draws are read again in the code before the merge.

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
