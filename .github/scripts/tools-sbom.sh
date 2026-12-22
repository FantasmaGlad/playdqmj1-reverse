#!/usr/bin/env bash
set -euo pipefail

if [ "$#" -ne 3 ]; then
  echo "usage: tools-sbom.sh <checkout> <target triple> <output directory>" >&2
  exit 2
fi

checkout=$(realpath "$1")
triple=$2
out=$(realpath -m "$3")
revision=$(git -C "$checkout" rev-parse HEAD)
version=$(sed -n 's/^version = "\(.*\)"$/\1/p' "$checkout/Cargo.toml" | head -n 1)
produced=("$checkout"/crates/{dqmj1-extract,dqmj1-inspect}/tools.cdx.json)
file="$out/playdqmj1-reverse-linux-${triple%%-*}.cdx.json"
trap 'rm -f "$checkout"/crates/*/tools.cdx.json' EXIT

SOURCE_DATE_EPOCH=$(git -C "$checkout" log -1 --format=%ct)
export SOURCE_DATE_EPOCH
(cd "$checkout" && cargo cyclonedx --quiet --format json --target "$triple" \
  --spec-version 1.5 --override-filename tools.cdx)

mkdir -p "$out"
jq --slurp --arg root "path+file://$checkout/" --arg revision "$revision" --arg version "$version" '
  def tool: del(.components) | .purl = "pkg:github/fantasmaglad/playdqmj1-reverse@\($revision)#crates/\(.name)";
  ("pkg:github/fantasmaglad/playdqmj1-reverse@" + $revision) as $release
  | walk(if type == "string" then split($root) | join("") else . end)
  | map(.metadata.component) as $tools
  | .[0]
    + {
        components: (($tools | map(tool)) + (map(.components[]) | unique_by(."bom-ref"))),
        dependencies: ([{ref: $release, dependsOn: ($tools | map(."bom-ref"))}]
          + (map(.dependencies[]) | unique_by(.ref)))
      }
  | .metadata.component = {
      type: "application",
      "bom-ref": $release,
      name: "playdqmj1-reverse",
      version: $version,
      licenses: [{license: {id: "MIT"}}],
      purl: $release
    }
' "${produced[@]}" > "$file"
if grep -nF -e "$checkout" -e "$HOME" -e file:// "$file"; then
  echo "ERROR: $file names a local path" >&2
  exit 1
fi
echo "$file"
