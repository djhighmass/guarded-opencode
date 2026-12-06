# Releasing

For the maintainer. A release has three parts: the tag, the archive attached to it, and a checksum file next to the archive. `guarded update` uses the checksum
to check that what it downloaded is what was published.

Run it as a script, so that any failed step stops everything (`bash -e release.sh`, or paste it after `set -euo pipefail`).

```bash
set -euo pipefail
VER=0.2.0                                   # the new version; the VERSION file on main must already say this
cd /path/to/your/guarded-opencode           # your checkout
git fetch origin && git checkout main && git pull --ff-only
[[ "$(git rev-parse HEAD)" == "$(git rev-parse origin/main)" ]] || { echo "local main differs from origin/main"; exit 1; }
[[ "$(cat VERSION)" == "$VER" ]] || { echo "VERSION does not say $VER: fix that first"; exit 1; }
OUT=$(mktemp -d)
git archive --format=tar.gz --prefix=guarded-opencode-$VER/ -o "$OUT/guarded-opencode-$VER.tar.gz" HEAD
(cd "$OUT" && sha256sum guarded-opencode-$VER.tar.gz > guarded-opencode-$VER.tar.gz.sha256 && cat guarded-opencode-$VER.tar.gz.sha256)
gh release create v$VER --target "$(git rev-parse HEAD)" --title v$VER --notes "SHA-256 of guarded-opencode-$VER.tar.gz: $(cut -d' ' -f1 "$OUT/guarded-opencode-$VER.tar.gz.sha256")" \
  "$OUT/guarded-opencode-$VER.tar.gz" "$OUT/guarded-opencode-$VER.tar.gz.sha256"
# afterwards: download both files back from the release and check them, exactly as a user's `guarded update` will
CHECK=$(mktemp -d) && cd "$CHECK"
curl -fsSLO https://github.com/djhighmass/guarded-opencode/releases/download/v$VER/guarded-opencode-$VER.tar.gz
curl -fsSLO https://github.com/djhighmass/guarded-opencode/releases/download/v$VER/guarded-opencode-$VER.tar.gz.sha256
sha256sum -c guarded-opencode-$VER.tar.gz.sha256
```

The two attached files must be named exactly `guarded-opencode-$VER.tar.gz` and `guarded-opencode-$VER.tar.gz.sha256` (the updater builds those addresses from the version),
and BOTH must be attached. A release with neither still works (`guarded update` says it cannot verify the download), but a release with the checksum and no archive file,
or a wrong archive file name, makes every `guarded update` fail until it is fixed. Do the last three lines: they are the check that a user's download will verify.

What the checksum does and does not do: it catches a damaged, truncated or swapped download. The checksum is published in the same place as the archive, so it does not
protect against a release published by someone who should not be publishing (that would need signatures, and a key that people already trust).
