# Contributing

The rules are those of PlayDQMJ1: [FantasmaGlad/playdqmj1-client, CONTRIBUTING.md](https://github.com/FantasmaGlad/playdqmj1-client/blob/main/docs/CONTRIBUTING.md). Contributions are accepted under the [MIT license](../LICENSE). Vulnerabilities: [SECURITY.md](SECURITY.md).

The checks a pull request must pass here:

```bash
cargo fmt --all --check
cargo clippy --workspace --all-targets --locked -- -D warnings
cargo test --workspace --locked
cargo deny check
python3 -m unittest discover -s diff-harness/tests -t diff-harness
```

The last command needs Python 3.12 or later and the packages of the harness, to install in a virtual environment:

```bash
python3 -m venv ../harness-venv && . ../harness-venv/bin/activate
pip install --require-hashes -r diff-harness/requirements.txt
```

With a European ROM of your own, `PLAYDQMJ1_ROM_EUR=/roms/game.nds cargo test --workspace --locked -- --include-ignored` runs the remaining tests. The path is absolute.

The harness runs the code of the game from the same ROM and compares it with [playdqmj1-core](https://github.com/FantasmaGlad/playdqmj1-core). It exits with 0 when every bench conforms, apart from the known gaps it names. `--help` lists the benches, what they do not compare and the known gaps:

```bash
python3 diff-harness/run.py /roms/game.nds
python3 diff-harness/run.py /roms/game.nds rules --case poison:3
python3 diff-harness/run.py /roms/game.nds --core ../playdqmj1-core
```

A change that narrows a known gap also updates its record in `diff-harness/harness/known.py` with the counts and digests the run prints.
