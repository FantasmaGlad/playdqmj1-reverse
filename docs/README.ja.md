<p align="center">
  <img src="cover.png" width="240" alt="ドラゴンクエストモンスターズ ジョーカーのパッケージ画像">
</p>

<h1 align="center">playdqmj1-reverse</h1>

<p align="center">
  <a href="../README.md">English</a> · <a href="README.fr.md">Français</a> · <b>日本語</b>
</p>

<p align="center">
  「ドラゴンクエストモンスターズ ジョーカー」の ROM を読み取るツールと、PlayDQMJ1 が元のゲームと同じ動作をすることの検証です。
</p>

<p align="center">
  <a href="https://play.dqmj1.wiki"><b>遊ぶ</b></a> ·
  <a href="https://github.com/FantasmaGlad/playdqmj1-client"><b>クライアント</b></a> ·
  <a href="https://security.dqmj1.wiki/ja/">セキュリティ</a>
</p>

<p align="center">
  <a href="https://codeberg.org/FantasmaGlad/playdqmj1-reverse"><picture><source media="(prefers-color-scheme: dark)" srcset="icons/codeberg-white.svg"><img src="icons/codeberg.svg" width="16" height="16" valign="middle" alt="Codeberg"></picture></a>&nbsp;バックアップ：<a href="https://codeberg.org/FantasmaGlad/playdqmj1-reverse">codeberg.org/FantasmaGlad/playdqmj1-reverse</a>
</p>

<p align="center">
  <a href="https://github.com/FantasmaGlad/playdqmj1-reverse/actions/workflows/ci.yml"><img src="https://github.com/FantasmaGlad/playdqmj1-reverse/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI"></a>
  <a href="../LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue" alt="ライセンス：MIT"></a>
</p>

## インストール

各[リリース](https://github.com/FantasmaGlad/playdqmj1-reverse/releases)には、Linux アーカイブが 2 つあります（glibc 2.36 以降）。

| プロセッサ | アーカイブ |
| :--- | :--- |
| `x86_64` | `playdqmj1-reverse-linux-x86_64.tar.gz` |
| `aarch64` | `playdqmj1-reverse-linux-aarch64.tar.gz` |

[リリース鍵](https://security.dqmj1.wiki/ja/)で署名、チェックサム、来歴を確認するコマンドは、リリースノートにあります。ソースからは、どの OS でもビルドできます。

```sh
cargo install --locked --git \
  https://github.com/FantasmaGlad/playdqmj1-reverse \
  dqmj1-extract dqmj1-inspect
```

次のコマンドは、[playdqmj1-server](https://github.com/FantasmaGlad/playdqmj1-server) が読み込む16個のテーブルと、それぞれのサイズと SHA-256 を記した `manifest.json` を書き出します。

```sh
dqmj1-extract tables game.nds tables
```

テーブルが欠けているか壊れている場合は、その名前を示し、何も書き出しません。

各ツールのコマンドは `--help` で確認できます。ゲームのデータは含まれていません。ご自身の ROM を用意してください。

## セキュリティ

脆弱性は非公開で報告してください：[報告ページ](https://security.dqmj1.wiki/ja/)

## 開発に参加する

はじめに[貢献ガイド](CONTRIBUTING.md)と[行動規範](CODE_OF_CONDUCT.md)（英語）をお読みください。

## 関連リポジトリ

| リポジトリ | 内容 |
| :--- | :--- |
| [playdqmj1-client](https://github.com/FantasmaGlad/playdqmj1-client) | パソコンとブラウザ用のクライアント |
| [playdqmj1-web](https://github.com/FantasmaGlad/playdqmj1-web) | [play.dqmj1.wiki](https://play.dqmj1.wiki) |
| [playdqmj1-server](https://github.com/FantasmaGlad/playdqmj1-server) | 対戦サーバーと公開 API |
| [playdqmj1-core](https://github.com/FantasmaGlad/playdqmj1-core) | データ形式、バトル、通信プロトコル |
| [playdqmj1-decomp](https://github.com/FantasmaGlad/playdqmj1-decomp) | [reverse.dqmj1.wiki](https://reverse.dqmj1.wiki) |
| [playdqmj1-security](https://github.com/FantasmaGlad/playdqmj1-security) | 脆弱性の報告とリリース鍵 |
| [playdqmj1-wiki](https://github.com/FantasmaGlad/playdqmj1-wiki) | [dqmj1.wiki](https://dqmj1.wiki) |

## ライセンス

MIT：[LICENSE](../LICENSE)。パッケージ画像とゲーム『ドラゴンクエストモンスターズ ジョーカー』は、このライセンスの対象外です。その権利と音楽の権利は、すべて ARMOR PROJECT、BIRD STUDIO、SQUARE ENIX、SUGIYAMA KOBO に帰属します。PlayDQMJ1 はファンによる非公式のプロジェクトであり、SQUARE ENIX とは関係ありません。
