# Releasing

For the maintainer. A release has three parts: the tag, the archive attached to it, and a checksum file next to the archive. `guarded update` uses the checksum
to check that what it downloaded is what was published.

```bash
VER=0.2.0                                   # the new version; the VERSION file on main must already say this
cd /path/to/your/guarded-opencode           # your checkout
git checkout main && git pull --ff-only
[[ "$(cat VERSION)" == "$VER" ]] || echo "VERSION does not say $VER: fix that first"
OUT=$(mktemp -d)
git archive --format=tar.gz --prefix=guarded-opencode-$VER/ -o "$OUT/guarded-opencode-$VER.tar.gz" HEAD
(cd "$OUT" && sha256sum guarded-opencode-$VER.tar.gz > guarded-opencode-$VER.tar.gz.sha256 && cat guarded-opencode-$VER.tar.gz.sha256)   # paste this line into the release notes too
gh release create v$VER --target main --title v$VER --notes "..." "$OUT/guarded-opencode-$VER.tar.gz" "$OUT/guarded-opencode-$VER.tar.gz.sha256"
```

The two attached files must be named exactly `guarded-opencode-$VER.tar.gz` and `guarded-opencode-$VER.tar.gz.sha256` (the updater builds those addresses from the version).
Releases without them still work, but `guarded update` says it cannot verify the download.

What the checksum does and does not do: it catches a damaged, truncated or swapped download. The checksum is published in the same place as the archive, so it does not
protect against a release published by someone who should not be publishing (that would need signatures, and a key that people already trust).
