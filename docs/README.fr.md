<p align="center">
  <img src="cover.png" width="240" alt="Jaquette de Dragon Quest Monsters Joker">
</p>

<h1 align="center">playdqmj1-reverse</h1>

<p align="center">
  <a href="../README.md">English</a> · <b>Français</b> · <a href="README.ja.md">日本語</a>
</p>

<p align="center">
  Dragon Quest Monsters Joker (DQMJ1, Nintendo DS), rétro-ingénierie : outils pour la ROM, carte de ses fonctions et banc d'essai.
</p>

<p align="center">
  <a href="https://play.dqmj1.wiki/fr/"><b>Ouvrir la visionneuse</b></a> ·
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

Tout ce que contient ce dépôt vient de la lecture de la ROM et de l'exécution de son code. Le banc joue les mêmes combats avec le code d'origine et avec PlayDQMJ1, puis compare les résultats.

Chaque [version](https://github.com/FantasmaGlad/playdqmj1-reverse/releases/latest) contient `dqmj1-extract` et `dqmj1-inspect` pour Linux avec glibc 2.36 ou plus récente, sur `x86_64` et `aarch64`. Aucune donnée du jeu n'est incluse : apportez votre propre ROM.

Pour modifier le jeu lui-même, [DQMJ1 ROM Editor](https://github.com/ExcaliburZero/dqmj1_rom_editor), d'ExcaliburZero, permet de choisir les monstres de chaque rencontre, boss, monstres de départ et monstres offerts compris, ainsi que les ensembles de compétences, puis d'exporter la ROM modifiée. Il a une interface graphique pour Windows et Linux, et fonctionne avec les versions nord-américaine et japonaise.

## Contribuer

Lisez d'abord le [guide de contribution](CONTRIBUTING.md) et le [code de conduite](CODE_OF_CONDUCT.md), en anglais.

## Autres dépôts

| Dépôt | Contenu |
| :--- | :--- |
| [playdqmj1-client](https://github.com/FantasmaGlad/playdqmj1-client) | Le client, pour ordinateur et navigateur |
| [playdqmj1-web](https://github.com/FantasmaGlad/playdqmj1-web) | [play.dqmj1.wiki](https://play.dqmj1.wiki/fr/) |
| [playdqmj1-server](https://github.com/FantasmaGlad/playdqmj1-server) | Serveur PvP et API publique |
| [playdqmj1-core](https://github.com/FantasmaGlad/playdqmj1-core) | Formats, combats et protocole |
| [playdqmj1-decomp](https://github.com/FantasmaGlad/playdqmj1-decomp) | [reverse.dqmj1.wiki](https://reverse.dqmj1.wiki/fr/) |
| [playdqmj1-music](https://github.com/FantasmaGlad/playdqmj1-music) | [music.dqmj1.wiki](https://music.dqmj1.wiki/fr/) |
| [playdqmj1-packages](https://github.com/FantasmaGlad/playdqmj1-packages) | [packages.dqmj1.wiki](https://packages.dqmj1.wiki/fr/) |
| [playdqmj1-security](https://github.com/FantasmaGlad/playdqmj1-security) | Signalement des failles et clés des versions |
| [playdqmj1-wiki](https://github.com/FantasmaGlad/playdqmj1-wiki) | [dqmj1.wiki](https://dqmj1.wiki/fr/) |

## Licence

MIT : [LICENSE](../LICENSE). Elle ne couvre ni la jaquette, ni le jeu Dragon Quest Monsters Joker. Tous les droits sur les deux, et sur la musique, appartiennent à ARMOR PROJECT, BIRD STUDIO, SQUARE ENIX et SUGIYAMA KOBO. PlayDQMJ1 est un projet de fans non officiel, sans lien avec SQUARE ENIX. Les logos appartiennent à leurs propriétaires.
