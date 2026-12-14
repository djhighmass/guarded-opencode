#!/usr/bin/env bash
# guarded update: download the latest RELEASE of guarded-opencode from GitHub, show what would change, and swap the folder only if you say yes.
# Usage:  guarded update [--check] [--yes]
#   --check   only look: exit status 10 = a newer release exists; 0 = up to date (or a git clone: use git); anything else = an error
#   --yes     do not ask before swapping (for scripts)
# It downloads the release's archive and its SHA-256 checksum over https (no checksum: refused) and refuses an archive with anything unexpected in it.
# It unpacks the release next to this folder, lists what is new or different, asks, then moves this whole folder to .update-backup/<date-time>/
# inside the new one and puts the new one in its place. Nothing is deleted. It never runs anything it downloaded, but `guarded` does the next time
# you start it (and so does `guarded check`, so that cannot detect a bad release). Releases are not signed: see docs/KNOWN-GAPS.md.
set -euo pipefail

REPO="djhighmass/guarded-opencode"
MAX_ARCHIVE=$((20 * 1024 * 1024))
MAX_UNPACKED=$((50 * 1024 * 1024))
MAX_ENTRIES=1000
sum=()   # the sha-256 command, chosen in main
REQUIRED=(guarded bin/render.py bin/update.sh config/base.jsonc VERSION)

die() { echo "guarded update: $*" >&2; exit 1; }
refuse() { die "$* Nothing was changed."; }

root=""; stage=""; backup=""
# shellcheck disable=SC2317,SC2329   # run by the EXIT trap (older shellcheck calls this SC2317, newer SC2329)
cleanup() {
  if [[ -n "$backup" && -e "$backup" ]]; then   # the old folder was moved into the stage and is not back (or has not been put in its final place): never delete it
    echo "guarded update: stopped halfway. Your previous folder is at $backup" >&2
    echo "  To go back to it:  mv '$backup' '$root'   (if '$root' does not exist yet)" >&2
  elif [[ -n "$stage" ]]; then
    rm -rf -- "$stage"
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP

CURL=(curl --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --user-agent guarded-opencode)   # https only, also after redirects
fetch() {   # fetch URL DEST LIMIT
  "${CURL[@]}" --max-time 120 --max-filesize "$3" --output "$2" "$1"
}

latest_tag() {
  local final
  final="$("${CURL[@]}" --head --max-time 60 --output /dev/null --write-out '%{url_effective}' "https://github.com/$REPO/releases/latest")" \
    || refuse "could not reach GitHub."
  if [[ "$final" =~ ^https://github\.com/$REPO/releases/tag/(v[0-9]+\.[0-9]+\.[0-9]+)$ ]]; then
    echo "${BASH_REMATCH[1]}"
  elif [[ "$final" == "https://github.com/$REPO/releases" ]]; then
    refuse "GitHub shows no release for this project (none published yet?), so there is nothing to update to."
  else
    refuse "the releases page led to an unexpected address ($final); the repository may have been renamed or moved."
  fi
}

hash_of() { local out; out="$("${sum[@]}" < "$1")"; echo "${out%% *}"; }   # from stdin: the tools then print no file name, and no leading backslash for odd names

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
  local parent
  root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
  parent="$(dirname "$root")"
  if [[ -e "$root/.git" ]]; then
    echo "This folder is a git clone, so update it with git instead:"
    echo "  git -C '$root' pull --ff-only"
    return 0
  fi
  [[ ! -L "$root/.update-backup" ]] \
    || refuse ".update-backup is a symbolic link, and I will not move things in and out through a link. Replace it with a regular folder (or remove it), then run guarded update again."
  local state="${GUARDED_STATE:-${XDG_DATA_HOME:-${HOME:-}/.local/share}/guarded-opencode}"   # where guarded keeps history, sign-ins and plugins: the same expression as STATE in guarded (line 8); keep the two in step
  [[ ! -d "$state" ]] || state="$(cd "$state" && pwd -P)"
  case "$state/" in "$root"/*) refuse "your settings folder ($state) is inside this folder, and the swap would move it into the backup. Move it somewhere outside (and set GUARDED_STATE to the new place), then run guarded update again." ;; esac
  local tool
  for tool in curl tar gzip mktemp; do command -v "$tool" >/dev/null || refuse "needs '$tool', which is not installed."; done
  if command -v sha256sum >/dev/null; then sum=(sha256sum)
  elif command -v shasum >/dev/null; then sum=(shasum -a 256)
  else refuse "needs 'sha256sum' (or 'shasum'), which is not installed."; fi

  local have="0.0.0"   # no VERSION file (a damaged copy): any release counts as newer
  if [[ -f "$root/VERSION" ]]; then
    have="$(tr -d '[:space:]' < "$root/VERSION")"
    [[ "$have" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] \
      || refuse "the installed VERSION ($have) is not a plain release number like 0.1.0, so I cannot tell whether this would be a downgrade. Fix or delete the VERSION file if you want to update."
  fi
  local tag ver
  tag="$(latest_tag)"; ver="${tag#v}"
  echo "Installed version: $have   Latest release: $ver"
  if [[ "$have" == "$ver" ]]; then echo "Already up to date."; return 0; fi
  if ! newer "$ver" "$have"; then echo "Your version is newer than the latest release; nothing to do."; return 0; fi
  if (( check )); then echo "(--check: nothing was changed. An update is available: exit status 10.)"; return 10; fi

  stage="$(mktemp -d "$parent/.guarded-update.XXXXXX")" \
    || refuse "cannot create a folder next to $root (is $parent writable?)."
  local name="guarded-opencode-$ver.tar.gz" top="guarded-opencode-$ver" base="https://github.com/$REPO/releases/download/$tag"
  local dl="$stage/download" new="$stage/new"
  mkdir "$dl" "$new"

  echo "Looking for a checksum at $base/$name.sha256 ..."
  fetch "$base/$name.sha256" "$dl/sum" 4096 \
    || refuse "could not download the release's checksum file. A release with no checksum is refused, because the download could not be verified."
  local expected="" line n=0 w1 w2 extra
  while read -r w1 w2 extra || [[ -n "$w1" ]]; do
    [[ -z "$extra" && "${w2#\*}" == "$name" ]] && { expected="$(printf '%s' "$w1" | tr 'A-F' 'a-f')"; n=$((n + 1)); }
  done < <(tr -d '\r' < "$dl/sum")
  [[ $n == 1 && "$expected" =~ ^[0-9a-f]{64}$ ]] \
    || refuse "the release's checksum file must contain exactly one SHA-256 line for $name; refusing."
  echo "Downloading $base/$name ..."
  fetch "$base/$name" "$dl/$name" "$MAX_ARCHIVE" || refuse "could not download the release archive."
  local got
  got="$(hash_of "$dl/$name")"
  [[ "$got" == "$expected" ]] || refuse "the download does not match the published checksum (expected $expected, got $got); refusing."
  echo "Checksum verified (sha256 ${got:0:16}...)."

  # look inside before unpacking anything (the size check is bounded, so a small archive that expands enormously is never fully expanded)
  [[ "$(gzip -dc -- "$dl/$name" | head -c $((MAX_UNPACKED + 1)) | wc -c)" -le "$MAX_UNPACKED" ]] || refuse "the download is larger than expected; refusing."
  local names types
  names="$(tar -tzf "$dl/$name")" || refuse "the download is not a valid archive; refusing."
  types="$(tar -tvzf "$dl/$name")" || refuse "the download is not a valid archive; refusing."
  local count=0
  while IFS= read -r line; do
    count=$((count + 1))
    [[ "$line" == "$top" || "$line" == "$top/"* ]] || refuse "the download has a file outside $top/ ($line); refusing."
    [[ "/$line/" != */../* && "$line" =~ ^[A-Za-z0-9._@+/\ -]+$ ]] || refuse "unsafe file name in the download ($line); refusing."
  done <<< "$names"
  (( count <= MAX_ENTRIES )) || refuse "the download has too many entries; refusing."
  while IFS= read -r line; do   # the first mode character is the entry type: only plain files and folders pass (GNU tar and bsdtar print it the same way)
    [[ "$line" =~ ^[-d][-rwxsStT]{9}[[:space:]] ]] || refuse "the download has something that is not a plain file or folder ($line); refusing."
  done <<< "$types"
  tar -xzf "$dl/$name" -C "$new" --strip-components=1 --no-same-owner || refuse "could not unpack the download."
  chmod -R u+rX -- "$new"   # a file or folder unpacked with no read permission would hide its size from the check below

  local f   # (only bash 3.2 features from here on: no globstar, no ${x,,}: this must run on a stock Mac)
  # the real contents of what was unpacked, bounded like the check above: a sparse file is tiny in the archive and huge here
  [[ "$(find "$new" -type f -exec cat {} + 2>/dev/null | head -c $((MAX_UNPACKED + 1)) | wc -c)" -le "$MAX_UNPACKED" ]] || refuse "the download unpacks to more than expected; refusing."
  for f in "${REQUIRED[@]}"; do [[ -f "$new/$f" ]] || refuse "the download does not look like guarded-opencode (missing $f)."; done
  [[ "$(tr -d '[:space:]' < "$new/VERSION")" == "$ver" ]] || refuse "this release is inconsistent (its VERSION file does not say $ver)."

  local rel why changes="" count_changed=0
  while IFS= read -r f; do   # file names were checked above: no line breaks
    rel="${f#"$new"/}"
    if [[ ! -e "$root/$rel" ]]; then why="new     "
    elif [[ "$(hash_of "$f")" != "$(hash_of "$root/$rel")" ]]; then why="changed "
    else continue; fi
    changes="$changes  $why $rel"$'\n'; count_changed=$((count_changed + 1))
  done < <(find "$new" -type f | sort)
  echo
  echo "$count_changed file(s) would be new or different in the release:"
  printf '%s' "$changes"
  echo
  echo "Your whole current folder is moved to .update-backup/<date-time>/ inside the new one, so a file you edited (for example config/allow.txt or"
  echo "config/base.jsonc) is replaced by the release's version, and your copy is in that backup. Nothing is deleted; history, sign-ins, saved settings and plugins are not touched."
  if (( ! yes )); then
    [[ -t 0 ]] || refuse "not a terminal, so I cannot ask. Re-run with --yes if you want it applied."
    local answer=""
    read -r -p "Apply these changes? [y/N] " answer || answer=""
    case "$answer" in [yY]|[yY][eE][sS]) ;; *) echo "Cancelled. Nothing was changed."; return 0 ;; esac
  fi

  backup="$new/.update-backup/$(date +%Y%m%d-%H%M%S)-$$"   # the process id keeps two updates in the same second apart
  mkdir -p "$new/.update-backup"
  mv -- "$root" "$backup" || refuse "could not move $root out of the way."
  if ! mv -- "$new" "$root"; then
    if mv -- "$backup" "$root"; then refuse "could not put the new folder in place; the old one is back."; fi
    die "could not put the new folder in place."   # cleanup() prints where the old folder is
  fi
  # older backups were inside the folder that was just moved: lift them up so they do not nest deeper at every update
  local stamp="${backup##*/}" old="$root/.update-backup/${backup##*/}"
  backup=""   # the old folder is now in its final place: cleanup() has nothing to keep
  for f in "$old"/.update-backup/*; do [[ -e "$f" ]] && mv -n -- "$f" "$root/.update-backup/"; done || true
  rmdir "$old/.update-backup" 2>/dev/null || true
  echo "Updated to $ver ($count_changed file(s) new or different). Your previous folder is saved in $root/.update-backup/$stamp"
  echo "Next: run  guarded check"
}

main "$@"
exit   # always: bash reads this script while it runs, and the update moves the folder it lives in, so it must not read on past here
