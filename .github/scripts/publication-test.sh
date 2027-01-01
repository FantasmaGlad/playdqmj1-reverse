#!/usr/bin/env bash
set -euo pipefail

scripts=$(dirname "$(realpath "$0")")
# shellcheck source=.github/scripts/release-bench.sh
source "$scripts/release-bench.sh" playdqmj1-reverse

create_files() {
  local arch file
  rm -rf "$work/dist"
  mkdir "$work/dist"
  for arch in x86_64 aarch64; do
    for file in "playdqmj1-reverse-linux-$arch.tar.gz" "playdqmj1-reverse-linux-$arch.cdx.json"; do
      echo "$file" > "$work/dist/$file"
      attest "$work/dist/$file"
    done
  done
}

check_verification() {
  local run=("$scripts/verify-release.sh" "$work/dist" v1.0.0 "$commit")
  create_files
  check "the expected attested files" accepted "${run[@]}"
  check "SHA256SUMS covers the eight files" "accepted 8" grep -c . "$work/dist/SHA256SUMS"
  check "SHA256SUMS already present" "not the expected ones" "${run[@]}"
  create_files
  rm "$work/dist/playdqmj1-reverse-linux-aarch64.cdx.json"
  check "an absent file" "not the expected ones" "${run[@]}"
  create_files
  echo altered >> "$work/dist/playdqmj1-reverse-linux-x86_64.tar.gz"
  check "a file altered after its attestation" "is not attested by $identity" "${run[@]}"
}

check_ceiling() {
  local root="$scripts/../.." ceiling page
  ceiling=$(sed -n 's/^GLIBC_CEILING=//p' "$scripts/check-tools.sh")
  for page in README.md docs/README.fr.md docs/README.ja.md .github/release/notes.md; do
    check "$page announces the glibc ceiling" accepted grep -qF "glibc $ceiling " "$root/$page"
  done
}

write_tool() {
  printf '%s\n' '#include <stdio.h>' '#include <string.h>' 'const char *path = PATH;' \
    'int main(int count, char **words) {' \
    '  int inspect = count > 0 && strstr(words[0], "dqmj1-inspect") != NULL;' \
    '  puts(inspect ? USAGE : "dqmj1-extract 1.0.0+" REVISION);' \
    '  return path[0] == 0;' '}' > "$work/tool.c"
}

compile() {
  mkdir -p "$work/tools"
  gcc "$work/tool.c" -o "$work/tools/dqmj1-extract" \
    -DPATH="\"${path:-/build}\"" -DREVISION="\"${revision:-0123456}\"" -DUSAGE="\"${usage:-usage: dqmj1-inspect <command>}\"" "$@"
  cp "$work/tools/dqmj1-extract" "$work/tools/dqmj1-inspect"
}

check_binaries() {
  local run=("$scripts/check-tools.sh" "$work/tools" 1.0.0 "$commit" /nonexistent/checkout)
  local hardened=(-fPIE -pie "-Wl,-z,relro,-z,now" "-Wl,-z,noexecstack")
  compile "${hardened[@]}"
  check "two hardened tools" accepted "${run[@]}"
  check "another version" "expected version 1.0.1" "$scripts/check-tools.sh" "$work/tools" 1.0.1 "$commit"
  compile -no-pie -fno-pie -Wl,-z,relro,-z,now
  check "a fixed address" "not a position independent executable" "${run[@]}"
  compile -fPIE -pie -Wl,-z,relro,-z,lazy
  check "lazy binding" "RELRO is partial" "${run[@]}"
  compile -fPIE -pie -Wl,-z,norelro,-z,now
  check "no RELRO" "no RELRO segment" "${run[@]}"
  compile "${hardened[@]}" -Wl,-z,execstack
  check "an executable stack" "the stack is executable" "${run[@]}"
  compile "${hardened[@]}" -Wl,-rpath,/opt/lib
  check "a library search path" "carries a library search path" "${run[@]}"
  path=/nonexistent/checkout/src/main.rs compile "${hardened[@]}"
  check "a build path" "names the build path /nonexistent/checkout" "${run[@]}"
  revision=fedcba9 compile "${hardened[@]}"
  check "another revision" "prints revision fedcba9" "${run[@]}"
  revision=0123456-modified compile "${hardened[@]}"
  check "a modified checkout" "prints revision 0123456-modified" "${run[@]}"
  usage="unrelated" compile "${hardened[@]}"
  check "another program" "dqmj1-inspect: it does not print its usage" "${run[@]}"
  compile "${hardened[@]}"
  rm "$work/tools/dqmj1-inspect"
  check "an absent tool" "dqmj1-inspect: absent or not executable" "${run[@]}"
  compile -no-pie -fno-pie
  mv "$work/tools/dqmj1-inspect" "$work/fixed"
  compile "${hardened[@]}"
  mv "$work/fixed" "$work/tools/dqmj1-inspect"
  check "a second tool that is not hardened" "dqmj1-inspect: not a position independent executable" "${run[@]}"
  compile "${hardened[@]}"
  sed 's/^GLIBC_CEILING=.*/GLIBC_CEILING=2.1/' "$scripts/check-tools.sh" > "$work/check-tools.sh"
  chmod +x "$work/check-tools.sh"
  check "a glibc above the ceiling" "the ceiling is 2.1" "$work/check-tools.sh" "$work/tools" 1.0.0 "$commit"
}

describe() {
  local tree
  tree=$(mktemp -d -p "$work")
  cp "$work/tools/"* "$tree/"
  mkdir -p "$tree/licenses/rust-standard-library"
  echo text | tee "$tree/LICENSE" "$tree/licenses/crates.tsv" > "$tree/licenses/rust-standard-library/COPYRIGHT-library.html"
  jq -n --arg version "$1" --arg revision "$commit" --arg target "$2-unknown-linux-gnu" \
    --arg rust "${rust-rustc 1.0.0}" --arg cc "${cc-gcc 1.0}" \
    '{name: "playdqmj1-reverse", version: $version, revision: $revision, target: $target, rust: $rust, cc: $cc}' > "$tree/version.json"
  if [ "$#" -gt 2 ]; then
    rm "$tree/$3"
  fi
  (cd "$tree" && tar --create --gzip --file "$work/archive.tar.gz" -- *)
}

check_archive() {
  local run=("$scripts/run-archive.sh" "$work/archive.tar.gz" 1.0.0 "$commit") arch
  arch=$(uname -m)
  compile -fPIE -pie "-Wl,-z,relro,-z,now" "-Wl,-z,noexecstack"
  describe 1.0.0 "$arch"
  check "a complete archive" accepted "${run[@]}"
  describe 1.0.1 "$arch"
  check "a description of another version" "version.json does not describe 1.0.0" "${run[@]}"
  describe 1.0.0 sparc64
  check "a description of another target" "version.json does not describe 1.0.0" "${run[@]}"
  rust="" describe 1.0.0 "$arch"
  check "a description without its compilers" "with its compilers" "${run[@]}"
  describe 1.0.0 "$arch" licenses/crates.tsv
  check "an archive without the list of crates" "lacks licenses/crates.tsv" "${run[@]}"
  describe 1.0.0 "$arch" dqmj1-inspect
  check "an archive without one tool" "dqmj1-inspect: absent or not executable" "${run[@]}"
}

rebuilt() {
  mkdir -p "$work/published" "$work/rebuilt"
  mv "$work/archive.tar.gz" "$work/$1/playdqmj1-reverse-linux-x86_64.tar.gz"
  echo "${2:-materials}" > "$work/$1/playdqmj1-reverse-linux-x86_64.cdx.json"
}

check_comparison() {
  local run=("$scripts/compare-release.sh" "$work/published" "$work/rebuilt" x86_64)
  describe 1.0.0 x86_64
  rebuilt published
  cp "$work/published/"* "$work/rebuilt/"
  check "a release rebuilt byte for byte" "accepted x86_64: rebuilt byte for byte" "${run[@]}"
  cc="gcc 2.0" describe 1.0.0 x86_64
  rebuilt rebuilt
  check "a release built by another C compiler" "accepted ::warning" "${run[@]}"
  check "the two C compilers are named" "gcc 1.0 / this machine has rustc 1.0.0, gcc 2.0" "${run[@]}"
  rust="rustc 2.0.0" describe 1.0.0 x86_64
  rebuilt rebuilt
  check "a release built by another Rust compiler" "accepted ::warning" "${run[@]}"
  describe 1.0.0 x86_64 LICENSE
  rebuilt rebuilt
  check "another archive from the same compilers" "ERROR: x86_64: the same compilers give another archive" "${run[@]}"
  cc="gcc 2.0" describe 1.0.0 x86_64
  rebuilt rebuilt altered
  check "another bill of materials" "ERROR: x86_64: the bill of materials differs" "${run[@]}"
}

write_tool
check_verification
check_ceiling
check_binaries
check_archive
check_comparison
[ "$failures" -eq 0 ]
