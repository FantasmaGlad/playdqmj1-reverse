<p align="center">
  <img src="cover.png" width="240" alt="Jaquette de Dragon Quest Monsters: Joker">
</p>

<h1 align="center">playdqmj1-reverse</h1>

<p align="center">
  <a href="../README.md">English</a> · <b>Français</b> · <a href="README.ja.md">日本語</a>
</p>

<p align="center">
  Outils qui lisent une ROM de Dragon Quest Monsters: Joker, et preuves que PlayDQMJ1 se comporte comme elle.
</p>

<p align="center">
  <a href="https://play.dqmj1.wiki"><b>Jouer</b></a> ·
  <a href="https://github.com/FantasmaGlad/playdqmj1-client"><b>Le client</b></a> ·
  <a href="https://security.dqmj1.wiki/fr/">Sécurité</a>
</p>

<p align="center">
  <a href="https://codeberg.org/FantasmaGlad/playdqmj1-reverse"><picture><source media="(prefers-color-scheme: dark)" srcset="icons/codeberg-white.svg"><img src="icons/codeberg.svg" width="16" height="16" valign="middle" alt="Codeberg"></picture></a>&nbsp;Copie de secours :&nbsp;<a href="https://codeberg.org/FantasmaGlad/playdqmj1-reverse">codeberg.org/FantasmaGlad/playdqmj1-reverse</a>
</p>

<p align="center">
  <a href="https://github.com/FantasmaGlad/playdqmj1-reverse/actions/workflows/ci.yml"><img src="https://github.com/FantasmaGlad/playdqmj1-reverse/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="../LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue" alt="Licence : MIT"></a>
</p>

## Installer

Chaque [version](https://github.com/FantasmaGlad/playdqmj1-reverse/releases) contient deux archives Linux, pour glibc 2.36 ou plus récente :

| Processeur | Archive |
| :--- | :--- |
| `x86_64` | `playdqmj1-reverse-linux-x86_64.tar.gz` |
| `aarch64` | `playdqmj1-reverse-linux-aarch64.tar.gz` |

Ses notes donnent les commandes qui contrôlent la signature, la somme et la provenance avec la [clé des versions](https://security.dqmj1.wiki/fr/). Depuis les sources, sur tout système :

```sh
cargo install --locked --git \
  https://github.com/FantasmaGlad/playdqmj1-reverse \
  dqmj1-extract dqmj1-inspect
```

Cette commande écrit les seize tables que lit [playdqmj1-server](https://github.com/FantasmaGlad/playdqmj1-server), et `manifest.json` avec la taille et le SHA-256 de chacune :

```sh
dqmj1-extract tables game.nds tables
```

Elle nomme une table absente ou abîmée, et n'écrit alors rien.

Chaque outil donne ses commandes avec `--help`. Aucune donnée du jeu n'est incluse : apportez votre propre ROM.

## Sécurité

Signaler une faille en privé : [page de signalement](https://security.dqmj1.wiki/fr/).

## Contribuer

Lisez d'abord le [guide de contribution](CONTRIBUTING.md) et le [code de conduite](CODE_OF_CONDUCT.md), en anglais.

## Autres dépôts

| Dépôt | Contenu |
| :--- | :--- |
| [playdqmj1-client](https://github.com/FantasmaGlad/playdqmj1-client) | Le client, pour ordinateur et navigateur |
| [playdqmj1-web](https://github.com/FantasmaGlad/playdqmj1-web) | [play.dqmj1.wiki](https://play.dqmj1.wiki) |
| [playdqmj1-server](https://github.com/FantasmaGlad/playdqmj1-server) | Serveur PvP et API publique |
| [playdqmj1-core](https://github.com/FantasmaGlad/playdqmj1-core) | Formats, combats et protocole |
| [playdqmj1-decomp](https://github.com/FantasmaGlad/playdqmj1-decomp) | [reverse.dqmj1.wiki](https://reverse.dqmj1.wiki) |
| [playdqmj1-security](https://github.com/FantasmaGlad/playdqmj1-security) | Signalement des failles et clés des versions |
| [playdqmj1-wiki](https://github.com/FantasmaGlad/playdqmj1-wiki) | [dqmj1.wiki](https://dqmj1.wiki) |

## Licence

MIT : [LICENSE](../LICENSE). Elle ne couvre ni la jaquette, ni le jeu Dragon Quest Monsters: Joker : tous les droits sur les deux, et sur la musique, appartiennent à ARMOR PROJECT, BIRD STUDIO, SQUARE ENIX et SUGIYAMA KOBO. PlayDQMJ1 est un projet de fans non officiel, sans lien avec SQUARE ENIX.
