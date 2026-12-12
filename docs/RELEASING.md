# Releasing

For the maintainer. A release has three parts: the tag, the archive attached to it, and a checksum file next to the archive. `guarded update` requires the checksum
to check that what it downloaded is what was published.

Run it as a script (`bash release.sh`) so that any failed step stops everything. It builds the files, uploads them to a DRAFT release, downloads them back and checks them,
and only then publishes.

```bash
set -euo pipefail
VER=0.2.0                                   # the new version; the VERSION file on main must already say this
cd /path/to/your/guarded-opencode           # your checkout
git fetch origin
git checkout main
git pull --ff-only
REMOTE_MAIN=$(git ls-remote origin refs/heads/main | cut -f1)      # assigned on its own line: if the lookup fails, the script stops here
[[ -n "$REMOTE_MAIN" && "$(git rev-parse HEAD)" == "$REMOTE_MAIN" ]] || { echo "local main is not the same as origin/main"; exit 1; }
[[ "$(git show HEAD:VERSION)" == "$VER" ]] || { echo "the COMMITTED VERSION does not say $VER: commit the version change first"; exit 1; }   # HEAD is what gets archived
EXISTING_TAG=$(git ls-remote --tags origin "v$VER")                # again on its own line, so a failed lookup stops the script
[[ -z "$EXISTING_TAG" ]] || { echo "tag v$VER already exists"; exit 1; }
if command -v sha256sum >/dev/null; then SUM="sha256sum"; else SUM="shasum -a 256"; fi   # macOS has shasum, not sha256sum
OUT=$(mktemp -d)
git archive --format=tar.gz --prefix=guarded-opencode-$VER/ -o "$OUT/guarded-opencode-$VER.tar.gz" HEAD
( cd "$OUT"; $SUM guarded-opencode-$VER.tar.gz > guarded-opencode-$VER.tar.gz.sha256; cat guarded-opencode-$VER.tar.gz.sha256 )
gh release create "v$VER" --draft --target "$(git rev-parse HEAD)" --title "v$VER" \
  --notes "SHA-256 of guarded-opencode-$VER.tar.gz: $(cut -d' ' -f1 "$OUT/guarded-opencode-$VER.tar.gz.sha256")" \
  "$OUT/guarded-opencode-$VER.tar.gz" "$OUT/guarded-opencode-$VER.tar.gz.sha256"
# download the two files back from the draft and check them, as a user's `guarded update` will
CHECK=$(mktemp -d)
gh release download "v$VER" --dir "$CHECK" --pattern "guarded-opencode-$VER.tar.gz*"
cmp "$CHECK/guarded-opencode-$VER.tar.gz" "$OUT/guarded-opencode-$VER.tar.gz"
( cd "$CHECK"; $SUM -c guarded-opencode-$VER.tar.gz.sha256 )
gh release edit "v$VER" --draft=false --latest      # only now does the release (and its tag) become public
```

The two attached files must be named exactly `guarded-opencode-$VER.tar.gz` and `guarded-opencode-$VER.tar.gz.sha256` (the updater builds those addresses from the version),
and BOTH must be attached. A release without the checksum file, or with a wrong archive file name, makes every `guarded update` refuse until it is fixed. Do the last three lines: they are the check that a user's download will verify.

What the checksum does and does not do: it catches a damaged, truncated or swapped download. The checksum is published in the same place as the archive, so it does not
protect against a release published by someone who should not be publishing (that would need signatures, and a key that people already trust).

`bin/update.py` stays in the archive until 0.3.0 as an empty placeholder: the updater of a 0.1.x install refuses a release that has no `bin/update.py`, so removing it would stop those installs from updating.
Delete it (and this paragraph) in the first release after they have had time to update.
