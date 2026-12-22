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

With a European ROM of your own, `PLAYDQMJ1_ROM_EUR=/roms/game.nds cargo test --workspace --locked -- --include-ignored` runs the remaining tests. The path is absolute.
