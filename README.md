# playdqmj1-reverse

Reverse-engineering and verification toolkit for PlayDQMJ1. It hosts multi-region ROM extraction, inspection utilities, headless analysis scripts, and differential tests.

## Workspace

| Component | Role |
| :--- | :--- |
| `dqmj1-extract` | Multi-region ROM verification and asset extraction |
| `dqmj1-inspect` | Binary format inspection, battle trace verification, and formula CLI |
| `ghidra` | Automated headless analysis scripts |
| `diff-harness` | ARM9/Overlay 1 Unicorn and emulator differential verification harness |

## Related

| Repository | Role |
| :--- | :--- |
| [playdqmj1-core](https://github.com/FantasmaGlad/playdqmj1-core) | Core formats, save handling, deterministic battle simulation, and binary protocol |
| [playdqmj1-reverse](https://github.com/FantasmaGlad/playdqmj1-reverse) | ROM extraction, inspection, and differential verification tools |
| [playdqmj1-client](https://github.com/FantasmaGlad/playdqmj1-client) | Native and WebAssembly renderer, DS audio synthesizer, and F3 diagnostics |
| [playdqmj1-server](https://github.com/FantasmaGlad/playdqmj1-server) | WebSocket PvP server, ranked results, and public HTTP API |
| [playdqmj1-web](https://github.com/FantasmaGlad/playdqmj1-web) | Game page and public portal for play.dqmj1.wiki |

## License

MIT: [LICENSE](LICENSE).
