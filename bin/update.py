#!/usr/bin/env python3
"""guarded update: download the latest RELEASE of guarded-opencode from GitHub, show what would change, and replace the files only if you say yes.

Usage:  guarded update [--check] [--yes] [--allow-unverified]
  --check             only show what would change; change nothing. Exit status: 10 = an update is available; 0 = up to date (or a git clone, which is not checked here: use git); any other status = an error
  --yes               do not ask before writing (for scripts); refuses a release that publishes no checksum...
  --allow-unverified  ...unless you also pass this

What it does and does not do:
- It asks GitHub which release is the latest (a tag such as v0.2.0), then fetches that release's archive (and its checksum file, if published): over https, read into memory.
  It never follows the main branch. If no release exists yet it stops.
- If the release publishes a SHA-256 checksum (guarded-opencode-X.Y.Z.tar.gz.sha256 next to the release's archive file guarded-opencode-X.Y.Z.tar.gz), it downloads that
  archive file and it must match the checksum or nothing is written. With no checksum published it falls back to the tag's archive and says so.
  The checksum comes from the same place as the archive: it catches a damaged or swapped download, not a release published by someone you should not trust.
- It refuses anything unexpected in that file (absolute paths, "..", links, devices, too many or too large files, a VERSION that does not match the tag).
- It lists every file that is new or different, and asks before writing.
- It writes only inside this tool's folder, one file at a time, after checking every destination first, and writes VERSION last (so a failed update is
  retried next time). It never deletes files, and the updater itself never runs anything it downloaded. Your history, sign-ins, saved settings and downloaded
  plugins live outside this folder and are not touched.
- BUT the next time you start `guarded` it runs the files it just wrote, and so does `guarded check`, which therefore cannot detect a bad release. Releases are
  not signed. A published checksum only catches a damaged or swapped download. The protection is https, that checksum, your trust in whoever can publish a release here,
  and the file list this command shows you.
- A file you edited INSIDE this folder (for example config/allow.txt or config/base.jsonc) is replaced by the release's version. Before replacing anything
  it saves your current copy to .update-backup/<date-time>/ in this folder, so you can restore or re-apply your edit. Run `guarded check` afterwards.
- A folder made with `git clone` is not touched: it tells you to run `git pull` instead.
"""
import argparse, fcntl, gzip, hashlib, http.client, io, json, os, pathlib, re, shutil, sys, tarfile, tempfile, time, urllib.error, urllib.request, zlib

REPO = "djhighmass/guarded-opencode"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
TAG_RE = re.compile(r"v[0-9]+\.[0-9]+\.[0-9]+")
MAX_BYTES = 20 * 1024 * 1024
MAX_MEMBERS = 1000                # every entry in the archive counts, directories too
MAX_UNPACKED = 50 * 1024 * 1024   # a small .tar.gz can expand enormously, so the unpacked size is capped too
REQUIRED = ["guarded", "bin/render.py", "bin/update.py", "config/base.jsonc", "VERSION"]


def die(msg):
    sys.exit(f"guarded update: {msg}")


class HttpsOnlyRedirects(urllib.request.HTTPRedirectHandler):
    """Refuse a redirect to anything but https BEFORE it is requested, so nothing is ever sent in clear text."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not newurl.startswith("https://"):
            raise urllib.error.HTTPError(req.full_url, code, f"the server redirected to a non-https address ({newurl!r})", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(HttpsOnlyRedirects)


def fetch(url, limit=MAX_BYTES):
    """Download one https address into memory (at most `limit` bytes). Raises ValueError, an OSError (URLError) or http.client.HTTPException on any problem."""
    if not url.startswith("https://"):
        raise ValueError(f"only https:// addresses are allowed (got {url!r})")
    req = urllib.request.Request(url, headers={"User-Agent": "guarded-opencode"})
    with OPENER.open(req, timeout=60) as r:
        if not r.geturl().startswith("https://"):   # belt and braces: the redirect handler already refuses http://
            raise ValueError(f"the server redirected to a non-https address ({r.geturl()!r})")
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("the download is larger than expected")
    return data


def parse_version(v):
    m = re.fullmatch(r"([0-9]+)\.([0-9]+)\.([0-9]+)", v)
    return tuple(map(int, m.groups())) if m else None


LATEST_PAGE = f"https://github.com/{REPO}/releases/latest"
TAG_PAGE_RE = re.compile(r"https://github\.com/" + re.escape(REPO) + r"/releases/tag/(v[0-9]+\.[0-9]+\.[0-9]+)")


def latest_tag_from_page():
    """The API allows few requests an hour per address. The public releases page has no such limit: it redirects to .../releases/tag/<latest tag>."""
    req = urllib.request.Request(LATEST_PAGE, headers={"User-Agent": "guarded-opencode"})
    with OPENER.open(req, timeout=60) as r:
        final = r.geturl()
    m = TAG_PAGE_RE.fullmatch(final)
    if m:
        return m.group(1)
    if final == f"https://github.com/{REPO}/releases":
        raise ValueError("it shows no release (none has been published yet?)")
    raise ValueError(f"it led to an unexpected address ({final!r}); the repository may have been renamed or moved")


def resolve_release():
    """Ask GitHub for the latest release. Returns (version, archive_url), for example ("0.2.0", "https://.../v0.2.0.tar.gz")."""
    try:
        tag = json.loads(fetch(LATEST_API)).get("tag_name", "")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            die("GitHub answered 404 for the releases of this project. Either no release has been published yet (so there is nothing to update to), "
                "or the repository was renamed or made private. Nothing was changed.")
        if e.code not in (403, 429):
            die(f"could not read the latest release from GitHub: {e}")
        print(f"GitHub's API refused the request ({e.code}, usually its hourly limit for your network address); reading the public releases page instead.")
        try:
            tag = latest_tag_from_page()
        except (OSError, ValueError, http.client.HTTPException) as e2:
            die(f"could not read the latest release from GitHub ({e}; and from the releases page: {e2}). If this is the hourly limit, try again later. Nothing was changed.")
    except (OSError, ValueError, AttributeError, http.client.HTTPException) as e:
        die(f"could not read the latest release from GitHub: {e}")
    if not (isinstance(tag, str) and TAG_RE.fullmatch(tag)):
        die("no usable release found. Nothing was changed. (Releases are named like v0.2.0.)")
    return tag[1:], f"https://github.com/{REPO}/archive/refs/tags/{tag}.tar.gz"


def download_release(version, tag_url, allow_unverified=False):
    """Fetch the release archive. If the release publishes a checksum, the download must match it. Returns (archive bytes, verified).
    A release with no checksum is only used if allow_unverified is true (you are at the prompt, or you passed --allow-unverified)."""
    name = f"guarded-opencode-{version}.tar.gz"
    asset = f"https://github.com/{REPO}/releases/download/v{version}/{name}"
    print(f"Looking for a checksum at {asset}.sha256 ...")
    try:
        text = fetch(asset + ".sha256", limit=4096).decode("ascii", errors="replace")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        if not allow_unverified:
            die("this release has no published checksum, so the download cannot be verified, and --yes alone will not install it. Run it without --yes and read the list, "
                "or add --allow-unverified. (A checksum file with the wrong name looks exactly like no checksum.) Nothing was changed.")
        print("This release has no published checksum, so the download CANNOT BE VERIFIED (see docs/KNOWN-GAPS.md).")
        print(f"Downloading {tag_url} ...")
        return fetch(tag_url), False
    ours = []   # lines for OUR file, in sha256sum's format "<64 hex digits>  <file name>" (a leading * on the name means binary mode)
    for l in text.splitlines():
        tok = l.split()
        if len(tok) == 2 and (tok[1][1:] if tok[1].startswith("*") else tok[1]) == name:
            ours.append(tok[0].lower())
    if len(ours) != 1 or not re.fullmatch(r"[0-9a-f]{64}", ours[0]):
        die(f"the release's checksum file must contain exactly one SHA-256 line for {name}; refusing. Nothing was changed.")
    expected = ours[0]
    print(f"Downloading {asset} ...")
    data = fetch(asset)
    got = hashlib.sha256(data).hexdigest()
    if got != expected:
        die(f"the download does not match the published checksum (expected {expected}, got {got}); refusing. Nothing was changed.")
    print(f"Checksum verified (sha256 {got[:16]}...).")
    return data, True


def read_tree(data):
    """Return {relative path: (bytes, executable)} from the tarball, or stop on anything unexpected."""
    files, top, total, members = {}, None, 0, 0
    try:   # bound the UNPACKED size first: tarfile reads some header blocks whole into memory before any check of ours can run
        raw = gzip.GzipFile(fileobj=io.BytesIO(data)).read(MAX_UNPACKED + 4 * 1024 * 1024 + 1)
        if len(raw) > MAX_UNPACKED + 4 * 1024 * 1024:
            die("the download is larger than expected; refusing")
        tf = tarfile.open(fileobj=io.BytesIO(raw), mode="r:")
    except SystemExit:
        raise
    except Exception as e:
        die(f"the download is not a valid archive: {e}")
    try:
        with tf:
            for m in tf:
                if m.name == "pax_global_header" or m.type in (tarfile.XGLTYPE, tarfile.XHDTYPE):
                    continue
                members += 1
                if members > MAX_MEMBERS:
                    die("the download has too many entries; refusing")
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
                if not rel.isprintable() or "\\" in rel:
                    die(f"unsafe file name in the download: {rel!r}")   # a name with line breaks or escape codes could fake the list shown before you answer
                total += m.size
                if total > MAX_UNPACKED:
                    die("the download is larger than expected; refusing")
                files[rel] = (tf.extractfile(m).read(), bool(m.mode & 0o111))
    except (tarfile.TarError, EOFError, zlib.error, OSError) as e:
        die(f"the download is damaged or was cut short ({e}); nothing was changed")
    return files


def plan(root, files):
    """The files that are new or different, as [(relative path, "new" | "changed")]."""
    changes = []
    for rel, (data, exe) in sorted(files.items()):
        dest = root / rel
        if not dest.exists():
            changes.append((rel, "new"))
        elif dest.read_bytes() != data or (exe and not dest.stat().st_mode & 0o111):
            changes.append((rel, "changed"))
    return changes


def check_destinations(root, changes):
    """Stop, before anything is written, if a file to replace (or the backup folder) is a link or would land outside this folder."""
    if (root / ".update-backup").is_symlink():
        die(".update-backup is a symbolic link, and I will not write backups through a link. Replace it with a regular folder (or remove it), then run guarded update again. Nothing was changed.")
    root = root.resolve()
    for rel, _ in changes:
        dest = root / rel
        if dest.is_symlink():
            die(f"{rel} is a symbolic link, and I will not write through a link. Replace it with a regular file (or remove it), then run guarded update again. Nothing was changed.")
        if root not in dest.resolve().parents:
            die(f"refusing to write {rel}: it resolves outside this folder. Nothing was changed.")


def new_backup_dir(root):
    base = root / ".update-backup" / time.strftime("%Y%m%d-%H%M%S")
    base.parent.mkdir(exist_ok=True)
    backup, n = base, 1
    while True:                     # mkdir is atomic, so two updates (even at the same moment) never share one folder
        try:
            backup.mkdir()
            return backup
        except FileExistsError:
            n += 1
            backup = base.with_name(f"{base.name}-{n}")


def apply_changes(root, files, changes):
    """Write the changed files. Returns the folder holding the saved copies of replaced files (or None if nothing was replaced)."""
    root = root.resolve()
    check_destinations(root, changes)     # every destination is checked first, so a link cannot leave a half-updated install
    targets = [(rel, why, root / rel, *files[rel]) for rel, why in changes]
    targets.sort(key=lambda t: t[0] == "VERSION")   # VERSION last: it marks the update as complete
    backup, written = None, 0
    try:
        for rel, why, dest, _, _ in targets:        # save every file we are about to replace BEFORE replacing any
            if dest.exists():                       # decided now, not at listing time: you may have created the file while the question was open
                backup = backup or new_backup_dir(root)
                (backup / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, backup / rel)
        for rel, why, dest, data, exe in targets:
            dest.parent.mkdir(parents=True, exist_ok=True)
            mode = 0o755 if exe else (dest.stat().st_mode & 0o777 if dest.exists() else 0o644)   # keep the mode of a file we only change
            fd, tmp = tempfile.mkstemp(dir=dest.parent, prefix=".update-")
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(data)
                os.chmod(tmp, mode)
                written += 1    # counted BEFORE the replace: an interrupt in the middle of it may or may not have committed
                os.replace(tmp, dest)  # atomic: a running copy of the old file keeps working
            finally:
                pathlib.Path(tmp).unlink(missing_ok=True)
    except (OSError, KeyboardInterrupt) as e:
        what = repr(e) if isinstance(e, KeyboardInterrupt) else str(e)
        if not written:
            die(f"the update could not start: {what}. Nothing was changed." + (f" (Copies already saved are in {backup}.)" if backup else ""))
        die(f"the update stopped partway: {what}. Some files are already the new version, so run `guarded update` again BEFORE using guarded "
            "(VERSION is written last, so it still shows the old version and the next run will finish the job)."
            + (f" Your previous copies of replaced files are in {backup}." if backup else ""))
    return backup


def main(argv=None):
    ap = argparse.ArgumentParser(prog="guarded update", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--root", required=True, help=argparse.SUPPRESS)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--allow-unverified", action="store_true", help="with --yes: also accept a release that publishes no checksum")
    a = ap.parse_args(argv)
    root = pathlib.Path(a.root).resolve()

    if (root / ".git").exists():
        print(f"This folder is a git clone, so update it with git instead:\n  git -C {root} pull --ff-only")
        return

    try:   # one update at a time per folder: held from before the version is read until we return (released automatically if we are killed)
        lock = open(root / ".update-lock", "w")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        die("another guarded update is already running in this folder. Wait for it to finish. Nothing was changed.")
    except OSError as e:
        die(f"could not take the update lock in {root}: {e}. Nothing was changed.")
    with lock:
        update_locked(a, root)


def update_locked(a, root):
    vfile = root / "VERSION"
    have = vfile.read_text(errors="replace").strip() if vfile.exists() else "unknown"
    version, url = resolve_release()
    print(f"Installed version: {have}   Latest release: {version}")
    h = parse_version(have)
    if h is None and have != "unknown":
        die(f"the installed VERSION ({have!r}) is not a plain release number like 0.1.0, so I cannot tell whether this would be a downgrade. "
            "Fix or delete the VERSION file if you want to update. Nothing was changed.")
    if h and h >= parse_version(version):
        print("Already up to date." if h == parse_version(version) else "Your version is newer than the latest release; nothing to do.")
        return

    try:
        data, verified = download_release(version, url, allow_unverified=a.allow_unverified or a.check or not a.yes)   # --check writes nothing, so it can always look
        files = read_tree(data)
    except (OSError, ValueError, http.client.HTTPException) as e:
        die(f"could not download release {version}: {e}")
    for need in REQUIRED:
        if need not in files:
            die(f"the download does not look like guarded-opencode (missing {need}); nothing was changed")
    if files["VERSION"][0].decode(errors="replace").strip() != version:
        die(f"this release is inconsistent (its VERSION file does not say {version}); nothing was changed")

    try:
        changes = plan(root, files)
    except OSError as e:
        die(f"could not compare with the installed files: {e}. Nothing was changed.")
    if not changes:
        print("Already up to date.")
        return
    try:
        check_destinations(root, changes)
    except OSError as e:
        die(f"could not check the destinations: {e}. Nothing was changed.")
    print(f"\n{len(changes)} file(s) would be written inside {root}" + ("" if verified else " (from a download that could NOT be verified)") + ":")
    for rel, why in changes:
        print(f"  {why:8} {rel}")
    print("\nFiles marked 'changed' are REPLACED by the release's version. If you edited one of them (for example config/allow.txt or config/base.jsonc),")
    print("your copy is saved first in .update-backup/<date-time>/ inside this folder. Nothing is deleted; history, sign-ins, saved settings and plugins are not touched.")
    if a.check:
        print("(--check: nothing was changed. An update is available: exit status 10.)")
        sys.exit(10)
    if not a.yes:
        if not sys.stdin.isatty():
            die("not a terminal, so I cannot ask. Re-run with --yes if you want it applied.")
        try:
            answer = input("Apply these changes? [y/N] ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            answer = ""
        if answer not in ("y", "yes"):
            print("Cancelled. Nothing was changed.")
            return
    backup = apply_changes(root, files, changes)
    print(f"\nUpdated {len(changes)} file(s) to {version}." + (f" Your previous copies are in {backup}" if backup else ""))
    print("Next: run  guarded check")


if __name__ == "__main__":
    main()
