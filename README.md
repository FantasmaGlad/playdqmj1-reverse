<p align="center">
  <img src="docs/cover.png" width="240" alt="Cover art of Dragon Quest Monsters: Joker">
</p>

<h1 align="center">playdqmj1-reverse</h1>

<p align="center">
  <b>English</b> · <a href="docs/README.fr.md">Français</a> · <a href="docs/README.ja.md">日本語</a>
</p>

<p align="center">
  Tools that read a ROM of Dragon Quest Monsters: Joker, and proofs that PlayDQMJ1 behaves like it.
</p>

<p align="center">
  <a href="https://play.dqmj1.wiki"><b>Play</b></a> ·
  <a href="https://github.com/FantasmaGlad/playdqmj1-client"><b>The client</b></a> ·
  <a href="docs/SECURITY.md">Security</a>
</p>

<p align="center">
  <a href="https://codeberg.org/FantasmaGlad/playdqmj1-reverse"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/icons/codeberg-white.svg"><img src="docs/icons/codeberg.svg" width="16" height="16" valign="middle" alt="Codeberg"></picture></a>&nbsp;Backup copy:&nbsp;<a href="https://codeberg.org/FantasmaGlad/playdqmj1-reverse">codeberg.org/FantasmaGlad/playdqmj1-reverse</a>
</p>

<p align="center">
  <a href="https://github.com/FantasmaGlad/playdqmj1-reverse/actions/workflows/ci.yml"><img src="https://github.com/FantasmaGlad/playdqmj1-reverse/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue" alt="License: MIT"></a>
</p>

## Install

Each [release](https://github.com/FantasmaGlad/playdqmj1-reverse/releases) holds two Linux archives, for glibc 2.36 or later:

| Processor | Archive |
| :--- | :--- |
| `x86_64` | `playdqmj1-reverse-linux-x86_64.tar.gz` |
| `aarch64` | `playdqmj1-reverse-linux-aarch64.tar.gz` |

Its notes give the commands that check the signature, the checksum and the provenance with the [release key](https://security.dqmj1.wiki). From source, on any system:

```sh
cargo install --locked --git \
  https://github.com/FantasmaGlad/playdqmj1-reverse \
  dqmj1-extract dqmj1-inspect
```

This command writes the sixteen tables that [playdqmj1-server](https://github.com/FantasmaGlad/playdqmj1-server) reads, and `manifest.json` with the size and SHA-256 of each:

```sh
dqmj1-extract tables game.nds tables
```

It names a table that is missing or damaged, and then writes nothing.

Each tool prints its commands with `--help`. No game data is included: bring your own ROM.

## Security

Report a vulnerability privately: [security policy](docs/SECURITY.md).

## Contributing

Read the [contributing guide](docs/CONTRIBUTING.md) and the [code of conduct](docs/CODE_OF_CONDUCT.md) first.

## Related

| Repository | Content |
| :--- | :--- |
| [playdqmj1-client](https://github.com/FantasmaGlad/playdqmj1-client) | The client, for desktop and browser |
| [playdqmj1-web](https://github.com/FantasmaGlad/playdqmj1-web) | [play.dqmj1.wiki](https://play.dqmj1.wiki) |
| [playdqmj1-server](https://github.com/FantasmaGlad/playdqmj1-server) | PvP server and public API |
| [playdqmj1-core](https://github.com/FantasmaGlad/playdqmj1-core) | Formats, battles and protocol |
| [playdqmj1-decomp](https://github.com/FantasmaGlad/playdqmj1-decomp) | [reverse.dqmj1.wiki](https://reverse.dqmj1.wiki) |
| [playdqmj1-security](https://github.com/FantasmaGlad/playdqmj1-security) | Vulnerability reports and release keys |
| [playdqmj1-wiki](https://github.com/FantasmaGlad/playdqmj1-wiki) | [dqmj1.wiki](https://dqmj1.wiki) |

## License

MIT: [LICENSE](LICENSE). It covers neither the cover art nor the game Dragon Quest Monsters: Joker: all rights to both, and to the music, belong to ARMOR PROJECT, BIRD STUDIO, SQUARE ENIX and SUGIYAMA KOBO. PlayDQMJ1 is an unofficial fan project, not affiliated with SQUARE ENIX.
