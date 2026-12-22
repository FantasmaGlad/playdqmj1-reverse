## Files

| File | Content |
| :--- | :--- |
| `playdqmj1-reverse-linux-x86_64.tar.gz`, `playdqmj1-reverse-linux-aarch64.tar.gz` | `dqmj1-extract` and `dqmj1-inspect` for glibc 2.36 or later, licenses, `version.json` |
| `*.cdx.json` | CycloneDX bill of materials of each target |
| `*.sigstore.json` | Provenance attestation of each archive and bill of materials |
| `SHA256SUMS`, `SHA256SUMS.asc` | Checksums and their signature by the release key |

No game data is part of the release: the tools read your own ROM.

## Verification

```bash
repo=@REPOSITORY@
tag=v@VERSION@
file=playdqmj1-reverse-linux-$(uname -m).tar.gz
base=https://github.com/$repo/releases/download/$tag
for name in "$file" "$file.sigstore.json" SHA256SUMS SHA256SUMS.asc; do
  curl -fsSLO "$base/$name"
done
curl -fsSLO https://security.dqmj1.wiki/release.asc
gpg --show-keys --with-fingerprint release.asc
```

The last command must show the primary fingerprint of the release key, also given at [security.dqmj1.wiki](https://security.dqmj1.wiki): compare them. Stop if it says that the key is revoked or expired.

`7AF3 AFFC F710 2D5D 244F  1D6F 73F4 573A 6E27 8260`

Then check the signature with this key alone, the checksum and the provenance:

```bash
workflow=https://github.com/$repo/.github/workflows/release.yml
gpg --dearmor < release.asc > release.gpg &&
  gpgv --keyring ./release.gpg SHA256SUMS.asc SHA256SUMS &&
  sha256sum --check --ignore-missing SHA256SUMS &&
  gh attestation verify "$file" --bundle "$file.sigstore.json" \
    --repo "$repo" --cert-identity "$workflow@refs/tags/$tag"
```

Each command runs only when the one before succeeds. The file is verified when the last one succeeds.

## Installation

```bash
mkdir -p ~/.local/bin
tar --extract --gzip --file "$file" --directory ~/.local/bin \
  dqmj1-extract dqmj1-inspect
dqmj1-extract --help
```
