#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: compare-release.sh <directory of the published files> <directory of the rebuilt files> <architecture>" >&2
  exit 2
fi

published=$1
rebuilt=$2
arch=$3
name="playdqmj1-reverse-linux-$arch"

fail() {
  echo "ERROR: $arch: $1" >&2
  exit 1
}

compilers() {
  tar --extract --gzip --to-stdout --file "$1/$name.tar.gz" version.json | jq -er '"\(.rust), \(.cc)"'
}

cmp "$published/$name.cdx.json" "$rebuilt/$name.cdx.json" || fail "the bill of materials differs"
if cmp --silent "$published/$name.tar.gz" "$rebuilt/$name.tar.gz"; then
  echo "$arch: rebuilt byte for byte"
  exit 0
fi
released=$(compilers "$published") || fail "the published archive does not name its compilers"
present=$(compilers "$rebuilt") || fail "the rebuilt archive does not name its compilers"
[ "$released" != "$present" ] || fail "the same compilers give another archive"
echo "::warning::$arch: not compared, other compilers: the release has $released / this machine has $present"
