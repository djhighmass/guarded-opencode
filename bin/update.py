#!/usr/bin/env python3
"""guarded update: download the latest RELEASE of guarded-opencode from GitHub, show what would change, and replace the files only if you say yes.

Run it as:  guarded update [--check] [--yes]
  --check   only show what would change; change nothing
  --yes     do not ask (for scripts)

What it does and does not do:
- It asks GitHub which release is the latest (a tag such as v0.2.0), then fetches that tag's archive, one file over https, into memory.
  It never follows the main branch. If no release exists yet it stops.
- It refuses anything unexpected in that file (absolute paths, "..", links, devices, too many or too large files).
- It lists every file that is new or different, and asks before writing.
- It writes only inside this tool's folder, one file at a time. It never deletes files, never touches your settings, history, sign-ins
  or downloaded plugins (those live elsewhere), and never runs anything it downloaded. Run `guarded check` afterwards.
- A folder made with `git clone` is not touched: it tells you to run `git pull` instead.
"""
import argparse, hashlib, io, json, os, pathlib, re, sys, tarfile, tempfile, urllib.request

REPO = "djhighmass/guarded-opencode"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
TAG_RE = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
MAX_BYTES = 20 * 1024 * 1024
MAX_FILES = 500
MAX_UNPACKED = 50 * 1024 * 1024   # a small .tar.gz can expand enormously, so the unpacked size is capped too
REQUIRED = ["guarded", "bin/render.py", "bin/update.py", "config/base.jsonc", "VERSION"]


def die(msg):
    print(f"guarded update: {msg}", file=sys.stderr)
    sys.exit(1)


def fetch(url):
    # The URL can be overridden for testing (GUARDED_UPDATE_URL); only https or a local file is accepted.
    if not url.startswith(("https://", "file://")):
        die(f"refusing to use {url!r}: only https:// addresses are allowed")
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            data = r.read(MAX_BYTES + 1)
    except Exception as e:
        if url == LATEST_API and "404" in str(e):
            die("no release has been published yet, so there is nothing to update to. Nothing was changed.")
        die(f"could not download {url}: {e}")
    if len(data) > MAX_BYTES:
        die("the download is larger than expected; refusing")
    return data


def read_tree(data):
    """Return {relative path: (bytes, executable)} from the tarball, or stop on anything unexpected."""
    files, top, total = {}, None, 0
    try:
        tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:gz")
    except Exception as e:
        die(f"the download is not a valid archive: {e}")
    with tf:
        for m in tf:
            if m.name in ("pax_global_header",) or m.type in (tarfile.XGLTYPE, tarfile.XHDTYPE):
                continue
            parts = pathlib.PurePosixPath(m.name).parts
            if not parts or m.name.startswith("/") or ".." in parts:
                die(f"unsafe path in the download: {m.name!r}")
            if top is None:
                top = parts[0]
            if parts[0] != top:
                die("the download has more than one top-level folder; refusing")
            if m.isdir():
                continue
            if not m.isreg():
                die(f"unexpected entry in the download (not a plain file): {m.name!r}")
            rel = "/".join(parts[1:])
            if not rel or rel.startswith(("state/", ".git/")):
                continue
            total += m.size
            if len(files) >= MAX_FILES or total > MAX_UNPACKED:
                die("the download is larger than expected; refusing")
            files[rel] = (tf.extractfile(m).read(), bool(m.mode & 0o111))
    return files


def main():
    ap = argparse.ArgumentParser(prog="guarded update", add_help=False)
    ap.add_argument("--root", required=True)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--yes", action="store_true")
    a = ap.parse_args()
    root = pathlib.Path(a.root).resolve()

    if (root / ".git").exists():
        print(f"This folder is a git clone, so update it with git instead:\n  git -C {root} pull --ff-only")
        return

    vfile = root / "VERSION"
    have = vfile.read_text().strip() if vfile.exists() else "unknown"
    if os.environ.get("GUARDED_UPDATE_URL"):          # test hook: a local archive and the tag it claims to be
        url, tag = os.environ["GUARDED_UPDATE_URL"], os.environ.get("GUARDED_UPDATE_TAG", "v0.0.0")
    else:
        try:
            tag = json.loads(fetch(LATEST_API)).get("tag_name", "")
        except SystemExit:
            raise
        except Exception:
            die("could not read the latest release from GitHub")
        if not TAG_RE.fullmatch(tag or ""):
            die("no usable release found. Nothing was changed. (Releases are named like v0.2.0.)")
        url = f"https://github.com/{REPO}/archive/refs/tags/{tag}.tar.gz"
    print(f"Installed version: {have}   Latest release: {tag.lstrip('v')}")
    def num(v):
        return tuple(int(x) for x in v.split(".")) if re.fullmatch(r"[0-9]+(\.[0-9]+){2}", v) else None
    if not os.environ.get("GUARDED_UPDATE_URL") and num(have) and num(have) >= num(tag.lstrip("v")):
        print("Already up to date." if have == tag.lstrip("v") else "Your version is newer than the latest release; nothing to do.")
        return
    print(f"Downloading {url} ...")
    files = read_tree(fetch(url))
    for need in REQUIRED:
        if need not in files:
            die(f"the download does not look like guarded-opencode (missing {need}); nothing was changed")

    if files["VERSION"][0].decode().strip() != tag.lstrip("v"):
        die(f"this release is inconsistent (its VERSION file does not say {tag.lstrip('v')}); nothing was changed")
    changes = []
    for rel, (data, exe) in sorted(files.items()):
        dest = root / rel
        if not dest.exists():
            changes.append((rel, "new"))
        elif hashlib.sha256(dest.read_bytes()).digest() != hashlib.sha256(data).digest() or bool(os.stat(dest).st_mode & 0o111) != exe:
            changes.append((rel, "changed"))
    if not changes:
        print("Already up to date.")
        return

    print(f"\n{len(changes)} file(s) would be written inside {root}:")
    for rel, why in changes:
        print(f"  {why:8} {rel}")
    print("\nNothing is deleted, and your settings, history, sign-ins and plugins are not touched.")
    if a.check:
        print("(--check: nothing was changed)")
        return
    if not a.yes:
        if not sys.stdin.isatty():
            die("not a terminal, so I cannot ask. Re-run with --yes if you want it applied.")
        if input("Apply these changes? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Cancelled. Nothing was changed.")
            return

    for rel, _ in changes:    # check every destination first, so a failure cannot leave a half-updated install
        dest = root / rel
        if dest.is_symlink() or (root not in dest.resolve().parents):
            die(f"refusing to write {rel}: it resolves outside this folder. Nothing was changed.")
    for rel, _ in changes:
        data, exe = files[rel]
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".update-")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.chmod(tmp, 0o755 if exe else 0o644)
            os.replace(tmp, dest)  # atomic: a running copy of the old file keeps working
        except BaseException:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
    print(f"\nUpdated {len(changes)} file(s) to {tag.lstrip('v')}. Next: run  guarded check")


if __name__ == "__main__":
    main()
