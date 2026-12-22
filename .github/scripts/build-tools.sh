#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: build-tools.sh <checkout> <target directory> <target triple>" >&2
  exit 2
fi

checkout=$(realpath "$1")
target_directory=$(realpath -m "$2")
triple=$3
cargo_home=$(realpath "${CARGO_HOME:-$HOME/.cargo}")
sysroot=$(cd "$checkout" && rustc --print sysroot)

rust_flags=(
  "--remap-path-prefix=$checkout=/build"
  "--remap-path-prefix=$target_directory=/target"
  "--remap-path-prefix=$cargo_home=/cargo"
  "--remap-path-prefix=$sysroot=/rust"
)

unset RUSTFLAGS RUSTC_WRAPPER RUSTC_WORKSPACE_WRAPPER CARGO_BUILD_RUSTFLAGS
CARGO_ENCODED_RUSTFLAGS=$(IFS=$'\x1f' && echo "${rust_flags[*]}")
SOURCE_DATE_EPOCH=$(git -C "$checkout" log -1 --format=%ct)
export CARGO_ENCODED_RUSTFLAGS SOURCE_DATE_EPOCH CARGO_INCREMENTAL=0 CARGO_PROFILE_RELEASE_STRIP=symbols

(cd "$checkout" && cargo build --release --locked --workspace --bins \
  --target "$triple" --target-dir "$target_directory")
