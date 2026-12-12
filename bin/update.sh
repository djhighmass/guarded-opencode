#!/usr/bin/env bash
# guarded update: download the latest RELEASE of guarded-opencode from GitHub, show what would change, and swap the folder only if you say yes.
# Usage:  guarded update [--check] [--yes]
#   --check   only look: exit status 10 = a newer release exists; 0 = up to date (or a git clone, which this does not check: use git); anything else = an error
#   --yes     do not ask before swapping (for scripts)
# What it does and does not do:
# - It asks GitHub which release is the latest (a tag such as v0.2.0). It never follows the main branch.
# - It downloads that release's archive (guarded-opencode-X.Y.Z.tar.gz) and its checksum file (guarded-opencode-X.Y.Z.tar.gz.sha256) over https.
#   A release with no checksum is refused. The checksum comes from the same place as the archive, so it catches a damaged or swapped download,
#   not a release published by someone you should not trust (releases are not signed; see docs/KNOWN-GAPS.md).
# - It refuses an archive with anything unexpected in it (links, devices, absolute or ".." paths, odd file names, a VERSION that does not match the tag).
# - It unpacks the release NEXT TO this folder, lists every file that is new or different, and asks before changing anything.
# - Then it moves this whole folder to .update-backup/<date-time>/ inside the new one and puts the new one in its place. Nothing is deleted:
#   a file you edited (for example config/allow.txt) is replaced, and your edited copy is in the backup. History, sign-ins, saved settings and plugins live outside this folder.
# - The updater itself never runs anything it downloaded. But the next time you start `guarded` it runs the files it just installed, and so does
#   `guarded check`, which therefore cannot detect a bad release. Run `guarded check` after updating.
set -euo pipefail

REPO="djhighmass/guarded-opencode"
MAX_ARCHIVE=$((20 * 1024 * 1024))
MAX_UNPACKED=$((50 * 1024 * 1024))
MAX_ENTRIES=1000
REQUIRED=(guarded bin/render.py bin/update.sh config/base.jsonc VERSION)

die() { echo "guarded update: $*" >&2; exit 1; }

stage=""; backup=""; moved_root=""    # moved_root is set while the old folder is out of its place: then the stage must not be deleted
# shellcheck disable=SC2329   # run by the EXIT trap
cleanup() {
  if [[ -n "$moved_root" ]]; then
    echo "guarded update: stopped halfway. Your previous folder is at $backup" >&2
    echo "  To go back to it:  mv '$backup' '$moved_root'   (if '$moved_root' does not exist yet)" >&2
  elif [[ -n "$stage" ]]; then
    rm -rf -- "$stage"
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

fetch() {   # fetch URL DEST LIMIT
  curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' \
    --max-time 120 --max-filesize "$3" --user-agent guarded-opencode --output "$2" "$1"
}

latest_tag() {
  local final
  final="$(curl --fail --silent --show-error --head --location --proto '=https' --proto-redir '=https' --max-time 60 \
    --user-agent guarded-opencode --output /dev/null --write-out '%{url_effective}' "https://github.com/$REPO/releases/latest")" \
    || die "could not reach GitHub. Nothing was changed."
  if [[ "$final" =~ ^https://github\.com/$REPO/releases/tag/(v[0-9]+\.[0-9]+\.[0-9]+)$ ]]; then
    echo "${BASH_REMATCH[1]}"
  elif [[ "$final" == "https://github.com/$REPO/releases" ]]; then
    die "GitHub shows no release for this project (none published yet?), so there is nothing to update to. Nothing was changed."
  else
    die "the releases page led to an unexpected address ($final); the repository may have been renamed or moved. Nothing was changed."
  fi
}

newer() {   # newer A B: is version A higher than version B? (both are X.Y.Z)
  local IFS=. i; local -a a b
  read -ra a <<< "$1"; read -ra b <<< "$2"
  for i in 0 1 2; do
    (( 10#${a[i]} > 10#${b[i]} )) && return 0
    (( 10#${a[i]} < 10#${b[i]} )) && return 1
  done
  return 1
}

main() {
  local check=0 yes=0 arg
  for arg in "$@"; do
    case "$arg" in
      --check) check=1 ;;
      --yes) yes=1 ;;
      *) echo "guarded update: unknown option '$arg'. Usage: guarded update [--check] [--yes]" >&2; exit 2 ;;
    esac
  done
  local root parent
  root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
  parent="$(dirname "$root")"
  if [[ -e "$root/.git" ]]; then
    echo "This folder is a git clone, so update it with git instead:"
    echo "  git -C '$root' pull --ff-only"
    return 0
  fi
  local tool sum
  for tool in curl tar gzip mktemp; do command -v "$tool" >/dev/null || die "needs '$tool', which is not installed. Nothing was changed."; done
  if command -v sha256sum >/dev/null; then sum=(sha256sum); elif command -v shasum >/dev/null; then sum=(shasum -a 256)
  else die "needs 'sha256sum' (or 'shasum'), which is not installed. Nothing was changed."; fi

  local have
  have="$(tr -d '[:space:]' < "$root/VERSION" 2>/dev/null)" || have=""
  [[ "$have" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] \
    || die "the installed VERSION (${have:-missing}) is not a plain release number like 0.1.0, so I cannot tell whether this would be a downgrade. Fix or delete the VERSION file if you want to update. Nothing was changed."
  local tag ver
  tag="$(latest_tag)"; ver="${tag#v}"
  echo "Installed version: $have   Latest release: $ver"
  if [[ "$have" == "$ver" ]]; then echo "Already up to date."; return 0; fi
  if ! newer "$ver" "$have"; then echo "Your version is newer than the latest release; nothing to do."; return 0; fi
  if (( check )); then echo "(--check: nothing was changed. An update is available: exit status 10.)"; return 10; fi

  stage="$(mktemp -d "$parent/.guarded-update.XXXXXX")" \
    || die "cannot create a folder next to $root (is $parent writable?). Nothing was changed."
  local name="guarded-opencode-$ver.tar.gz" top="guarded-opencode-$ver" base="https://github.com/$REPO/releases/download/$tag"
  local dl="$stage/download" new="$stage/new"
  mkdir "$dl" "$new"

  echo "Looking for a checksum at $base/$name.sha256 ..."
  fetch "$base/$name.sha256" "$dl/sum" 4096 \
    || die "could not download the release's checksum file. A release with no checksum is refused, because the download could not be verified. Nothing was changed."
  local expected="" line n=0 w1 w2 extra
  while read -r w1 w2 extra || [[ -n "$w1" ]]; do
    [[ -z "$extra" && "${w2#\*}" == "$name" ]] && { expected="${w1,,}"; n=$((n + 1)); }
  done < "$dl/sum"
  [[ $n == 1 && "$expected" =~ ^[0-9a-f]{64}$ ]] \
    || die "the release's checksum file must contain exactly one SHA-256 line for $name; refusing. Nothing was changed."
  echo "Downloading $base/$name ..."
  fetch "$base/$name" "$dl/$name" "$MAX_ARCHIVE" || die "could not download the release archive. Nothing was changed."
  local got
  got="$("${sum[@]}" "$dl/$name" | cut -d' ' -f1)"
  [[ "$got" == "$expected" ]] || die "the download does not match the published checksum (expected $expected, got $got); refusing. Nothing was changed."
  echo "Checksum verified (sha256 ${got:0:16}...)."

  # look inside before unpacking anything
  local names types
  names="$(tar -tzf "$dl/$name")" || die "the download is not a valid archive; refusing. Nothing was changed."
  types="$(tar -tvzf "$dl/$name")" || die "the download is not a valid archive; refusing. Nothing was changed."
  [[ "$(gzip -dc -- "$dl/$name" | wc -c)" -le "$MAX_UNPACKED" ]] || die "the download is larger than expected; refusing. Nothing was changed."
  local count=0
  while IFS= read -r line; do
    count=$((count + 1))
    [[ "$line" == "$top" || "$line" == "$top/"* ]] || die "the download has a file outside $top/ ($line); refusing. Nothing was changed."
    [[ "/$line/" != */../* && "$line" =~ ^[A-Za-z0-9._@+/\ -]+$ ]] || die "unsafe file name in the download ($line); refusing. Nothing was changed."
  done <<< "$names"
  (( count <= MAX_ENTRIES )) || die "the download has too many entries; refusing. Nothing was changed."
  while IFS= read -r line; do
    [[ "$line" =~ ^[-d][-rwxsStT]{9}[[:space:]] ]] || die "the download has something that is not a plain file or folder ($line); refusing. Nothing was changed."
  done <<< "$types"
  tar -xzf "$dl/$name" -C "$new" --strip-components=1 --no-same-owner || die "could not unpack the download. Nothing was changed."

  shopt -s globstar dotglob nullglob
  local f
  for f in "$new"/**; do
    [[ ! -L "$f" ]] || die "the download contains a link; refusing. Nothing was changed."
  done
  for f in "${REQUIRED[@]}"; do [[ -f "$new/$f" ]] || die "the download does not look like guarded-opencode (missing $f); nothing was changed."; done
  [[ "$(tr -d '[:space:]' < "$new/VERSION")" == "$ver" ]] || die "this release is inconsistent (its VERSION file does not say $ver); nothing was changed."

  local -a lines=()
  local rel
  for f in "$new"/**; do
    [[ -f "$f" ]] || continue
    rel="${f#"$new"/}"
    if [[ ! -e "$root/$rel" ]]; then lines+=("new      $rel")
    elif [[ "$("${sum[@]}" "$f" | cut -d' ' -f1)" != "$("${sum[@]}" "$root/$rel" | cut -d' ' -f1)" ]]; then lines+=("changed  $rel"); fi
  done
  echo
  echo "${#lines[@]} file(s) would be new or different in the release:"
  printf '  %s\n' "${lines[@]}"
  echo
  echo "Your whole current folder is moved to .update-backup/<date-time>/ inside the new one, so a file you edited (for example config/allow.txt or"
  echo "config/base.jsonc) is replaced by the release's version, and your copy is in that backup. Nothing is deleted; history, sign-ins, saved settings and plugins are not touched."
  if (( ! yes )); then
    [[ -t 0 ]] || die "not a terminal, so I cannot ask. Re-run with --yes if you want it applied. Nothing was changed."
    local answer=""
    read -r -p "Apply these changes? [y/N] " answer || answer=""
    case "${answer,,}" in y|yes) ;; *) echo "Cancelled. Nothing was changed."; return 0 ;; esac
  fi

  backup="$new/.update-backup/$(date +%Y%m%d-%H%M%S)"
  mkdir -p "$new/.update-backup"
  mv -- "$root" "$backup" || die "could not move $root out of the way. Nothing was changed."
  moved_root="$root"
  if ! mv -- "$new" "$root"; then
    if mv -- "$backup" "$root"; then moved_root=""; die "could not put the new folder in place; the old one is back. Nothing was changed."; fi
    die "could not put the new folder in place."   # cleanup() prints where the old folder is
  fi
  # older backups were inside the folder that was just moved: lift them up so they do not nest deeper at every update
  local old="$root/.update-backup/${backup##*/}"
  for f in "$old"/.update-backup/*; do mv -n -- "$f" "$root/.update-backup/" || true; done
  rmdir "$old/.update-backup" 2>/dev/null || true
  moved_root=""
  echo "Updated to $ver (${#lines[@]} file(s) new or different). Your previous folder is saved in $root/.update-backup/${backup##*/}"
  echo "Next: run  guarded check"
}

main "$@"
exit
