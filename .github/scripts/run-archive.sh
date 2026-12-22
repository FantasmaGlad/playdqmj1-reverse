#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: run-archive.sh <archive> <version> <commit>" >&2
  exit 2
fi

scripts=$(dirname "$(realpath "$0")")
archive=$1
version=$2
commit=$3
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

tar --extract --gzip --file "$archive" --directory "$work"
target="$(uname -m)-unknown-linux-gnu"
jq -e --arg version "$version" --arg revision "$commit" --arg target "$target" \
  '(.rust | startswith("rustc ")) and (.cc | length > 0) and del(.rust, .cc) == {name: "playdqmj1-reverse", version: $version, revision: $revision, target: $target}' \
  "$work/version.json" > /dev/null \
  || { echo "ERROR: version.json does not describe $version at $commit for $target with its compilers" >&2; exit 1; }
for file in LICENSE licenses/crates.tsv licenses/rust-standard-library/COPYRIGHT-library.html; do
  [ -s "$work/$file" ] || { echo "ERROR: $archive lacks $file" >&2; exit 1; }
done
"$scripts/check-tools.sh" "$work" "$version" "$commit"
