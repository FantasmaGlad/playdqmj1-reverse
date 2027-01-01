<p align="center">
  <img src="docs/cover.png" width="240" alt="Cover art of Dragon Quest Monsters Joker">
</p>

<h1 align="center">playdqmj1-reverse</h1>

<p align="center">
  <b>English</b> · <a href="docs/README.fr.md">Français</a> · <a href="docs/README.ja.md">日本語</a>
</p>

<p align="center">
  Dragon Quest Monsters Joker (DQMJ1, Nintendo DS), reverse engineering: ROM tools, map of its functions and test bench.
</p>

<p align="center">
  <a href="https://play.dqmj1.wiki"><b>Open the viewer</b></a> ·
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

Everything in this repository comes from reading the ROM and from running its code. The bench plays the same battles with the original code and with PlayDQMJ1, and compares the results.

Each [release](https://github.com/FantasmaGlad/playdqmj1-reverse/releases/latest) holds `dqmj1-extract` and `dqmj1-inspect` for Linux with glibc 2.36 or later, on `x86_64` and `aarch64`. No game data is included: bring your own ROM.

To change the game itself, [DQMJ1 ROM Editor](https://github.com/ExcaliburZero/dqmj1_rom_editor) by ExcaliburZero edits who appears in each encounter, bosses, starters and gift monsters included, as well as the skill sets, then exports the patched ROM. It has a graphical interface for Windows and Linux, and works with the North American and Japanese versions.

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
| [playdqmj1-music](https://github.com/FantasmaGlad/playdqmj1-music) | [music.dqmj1.wiki](https://music.dqmj1.wiki) |
| [playdqmj1-packages](https://github.com/FantasmaGlad/playdqmj1-packages) | [packages.dqmj1.wiki](https://packages.dqmj1.wiki) |
| [playdqmj1-security](https://github.com/FantasmaGlad/playdqmj1-security) | Vulnerability reports and release keys |
| [playdqmj1-wiki](https://github.com/FantasmaGlad/playdqmj1-wiki) | [dqmj1.wiki](https://dqmj1.wiki) |

## License

MIT: [LICENSE](LICENSE). It covers neither the cover art nor the game Dragon Quest Monsters Joker. All rights to both, and to the music, belong to ARMOR PROJECT, BIRD STUDIO, SQUARE ENIX and SUGIYAMA KOBO. PlayDQMJ1 is an unofficial fan project, not affiliated with SQUARE ENIX. The logos belong to their owners.
