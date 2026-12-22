#!/usr/bin/env bash
set -euo pipefail

scripts=$(dirname "$(realpath "$0")")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export WORK="$work" GITHUB_REPOSITORY=owner/playdqmj1-reverse PATH="$work/bin:$PATH"
identity=https://github.com/owner/playdqmj1-reverse/.github/workflows/release.yml@refs/tags/v1.0.0
commit=0123456789abcdef0123456789abcdef01234567
failures=0

check() {
  local name=$1 expected=$2 outcome
  shift 2
  if outcome=$("$@" 2>&1); then
    outcome="accepted $outcome"
  fi
  if [[ "$outcome" == *"$expected"* ]]; then
    echo "OK $name"
  else
    echo "ERROR $name: $outcome, expected $expected"
    failures=$((failures + 1))
  fi
}

create_gh() {
  mkdir "$work/bin"
  cat > "$work/bin/gh" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
echo "$*" >> "$WORK/calls"
case "$1 $2" in
  "attestation verify")
    [ "$6" = --repo ] && [ "$8" = --cert-identity ] && [ "${10}" = --source-ref ] && [ "${12}" = --source-digest ]
    [ "${14}" = --deny-self-hosted-runners ]
    [ "$(cat "$5")" = "$7 $9 ${11} ${13} $(sha256sum "$3" | cut -d ' ' -f 1)" ]
    ;;
  "release create") ;;
  "api --paginate") cat "$WORK/releases" ;;
  "api --method")
    case "$3 $4" in
      DELETE*) ;;
      POST*) echo "## Generated list" ;;
      GET*) cat "$WORK/runs" ;;
    esac
    ;;
esac
STUB
  chmod +x "$work/bin/gh"
}

attest() {
  echo "owner/playdqmj1-reverse ${2:-$identity} refs/tags/v1.0.0 $commit $(sha256sum "$1" | cut -d ' ' -f 1)" > "$1.sigstore.json"
}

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
  local archive="$work/dist/playdqmj1-reverse-linux-x86_64.tar.gz"
  local run=("$scripts/verify-release.sh" "$work/dist" v1.0.0 "$commit")
  create_files
  check "the expected attested files" accepted "${run[@]}"
  check "SHA256SUMS covers the eight files" "accepted 8" grep -c . "$work/dist/SHA256SUMS"
  check "SHA256SUMS already present" "not the expected ones" "${run[@]}"
  create_files
  rm "$work/dist/playdqmj1-reverse-linux-aarch64.cdx.json"
  check "an absent file" "not the expected ones" "${run[@]}"
  create_files
  touch "$work/dist/extra"
  check "an extra file" "not the expected ones" "${run[@]}"
  create_files
  : > "$archive"
  check "an empty file" "empty or not a regular file" "${run[@]}"
  create_files
  mv "$archive" "$work/moved"
  ln -s "$work/moved" "$archive"
  check "a link" "empty or not a regular file" "${run[@]}"
  create_files
  echo altered >> "$archive"
  check "a file altered after its attestation" "is not attested by $identity" "${run[@]}"
  create_files
  attest "$archive" "${identity/release.yml/ci.yml}"
  check "an attestation of another workflow" "is not attested by $identity" "${run[@]}"
  attest "$archive" "${identity/v1.0.0/v0.9.0}"
  check "an attestation of another tag" "is not attested by $identity" "${run[@]}"
}

check_notes() {
  local notes="$scripts/../release/notes.md" fingerprint
  fingerprint=$(gpg --batch --quiet --show-keys --with-colons "$scripts/../release/playdqmj1-release-key.asc" | awk -F: '$1 == "fpr" {print $10; exit}')
  check "the notes give the fingerprint of the release key" accepted grep -qxF "\`$fingerprint\`" <(tr -d ' ' < "$notes")
  check "the notes accept a signature of this key only" accepted grep -qF 'gpgv --keyring ./release.gpg SHA256SUMS.asc SHA256SUMS &&' "$notes"
}

check_draft() {
  local run verified
  create_files
  "$scripts/verify-release.sh" "$work/dist" v1.0.0 "$commit" > /dev/null
  verified=$(sha256sum < "$work/dist/SHA256SUMS" | cut -d ' ' -f 1)
  run=("$scripts/draft-release.sh" "$work/dist" v1.0.0 "$scripts/../release/notes.md" "$verified")
  : > "$work/calls"
  : > "$work/releases"
  check "a first draft" "draft created" "${run[@]}"
  check "the release is only a draft" accepted grep -E '^release create v1\.0\.0 .*--draft --verify-tag ' "$work/calls"
  check "nothing publishes the release" accepted test -z "$(grep -E 'release edit|--draft=false|PATCH' "$work/calls" || true)"
  echo "41 true" > "$work/releases"
  check "a former draft is replaced" "removed the former draft 41" "${run[@]}"
  echo "42 false" > "$work/releases"
  : > "$work/calls"
  check "a published release" "already published" "${run[@]}"
  check "a published release is left alone" accepted test -z "$(grep -E 'DELETE|release create' "$work/calls" || true)"
  echo extra > "$work/dist/extra"
  check "a file added after verification" "the files to publish are not the verified ones" "${run[@]}"
  rm "$work/dist/extra"
  echo altered >> "$work/dist/playdqmj1-reverse-linux-x86_64.tar.gz"
  check "a file altered after verification" "the files changed after verification" "${run[@]}"
  verified=$(cd "$work/dist" && find . -type f ! -name SHA256SUMS -printf '%P\n' | sort | xargs sha256sum --)
  echo "$verified" > "$work/dist/SHA256SUMS"
  check "a file altered with its checksum" "is not the one that the verification wrote" "${run[@]}"
  echo "unreadable line" >> "$work/dist/SHA256SUMS"
  run[4]=$(sha256sum < "$work/dist/SHA256SUMS" | cut -d ' ' -f 1)
  check "a checksum list with an unreadable line" "the files changed after verification" "${run[@]}"
}

check_ceiling() {
  local root="$scripts/../.." ceiling page
  ceiling=$(sed -n 's/^GLIBC_CEILING=//p' "$scripts/check-tools.sh")
  for page in README.md docs/README.fr.md docs/README.ja.md .github/release/notes.md; do
    check "$page announces the glibc ceiling" accepted grep -qF "glibc $ceiling " "$root/$page"
  done
}

runs() {
  jq -n --arg commit "$commit" --argjson app "$2" --arg status "$3" --arg conclusion "$4" --argjson count "$1" \
    '{check_runs: [range($count) | {head_sha: $commit, app: {id: $app}, status: $status, conclusion: $conclusion, html_url: "url"}]}' \
    > "$work/runs"
}

check_ci() {
  local run=("$scripts/require-ci.sh" "$commit")
  runs 2 15368 completed success
  check "a commit whose checks succeeded" "accepted \"ci result\" succeeded" "${run[@]}"
  runs 0 15368 completed success
  check "a commit without check" "did not succeed" "${run[@]}"
  runs 1 15368 completed failure
  check "a failed check" "did not succeed" "${run[@]}"
  runs 1 15368 in_progress ""
  check "a check that is not finished" "did not succeed" "${run[@]}"
  runs 1 99 completed success
  check "a check written by another application" "did not succeed" "${run[@]}"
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

create_gh
write_tool
check_verification
check_notes
check_ceiling
check_draft
check_ci
check_binaries
check_archive
check_comparison
[ "$failures" -eq 0 ]
