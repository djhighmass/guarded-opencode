#!/usr/bin/env python3
"""Tests for `guarded update` (bin/update.py). No network and no OpenCode needed: archives are built in memory and the download
functions are replaced. Run:  python3 -I checks/update_test.py   (prints PASS or FAIL lines; exit code 1 if anything failed)."""
import contextlib, gzip, http.client, importlib.util, io, pathlib, sys, tarfile, tempfile, urllib.error

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("update", HERE.parent / "bin" / "update.py")
update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update)
real_resolve = update.resolve_release     # run_main() replaces update.resolve_release; the release-lookup tests need the real one

REQ = {"guarded": b"#!/bin/sh\n", "bin/render.py": b"", "bin/update.py": b"", "config/base.jsonc": b"", "VERSION": b"0.2.0\n"}


def archive(files, top="guarded-opencode-0.2.0", extra=None):
    """A .tar.gz as GitHub builds it: one top folder. `extra` is a list of ready-made (TarInfo, bytes|None) entries."""
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w") as t:   # mtime=0: the same files always give the same bytes (and so the same checksum)
        for name, data in files.items():
            ti = tarfile.TarInfo(f"{top}/{name}")
            ti.size, ti.mode = len(data), 0o755 if name == "guarded" else 0o644
            t.addfile(ti, io.BytesIO(data))
        for ti, data in extra or []:
            t.addfile(ti, io.BytesIO(data) if data is not None else None)
    return buf.getvalue()


def dies(fn, *args):
    """Run fn; return the message it stopped with, or None if it did not stop."""
    try:
        fn(*args)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else str(e.code)   # a real exit status stays an int: sys.exit("10") is NOT the same as sys.exit(10)
    return None


def link(name):
    ti = tarfile.TarInfo(name)
    ti.type, ti.linkname = tarfile.SYMTYPE, "/etc/passwd"
    return ti, None


failures = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"   {detail}"))
    if not ok:
        failures.append(name)


def installed(version="0.1.0", **extra):
    """A temporary 'installed' folder holding an older release."""
    d = pathlib.Path(tempfile.mkdtemp()).resolve()
    for name, data in {**REQ, "VERSION": version.encode() + b"\n", **extra}.items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(data)
    (d / "guarded").chmod(0o755)
    return d


def run_main(root, files, version="0.2.0", args=("--yes",), tty=False, answer="y", sums=None, unverified_ok=True):
    """Run update.main() with the release lookup and download replaced. Returns (stop message or None, archive downloads).
    sums: None = the release publishes no checksum; "good" = a correct one; or any text to serve as the checksum file."""
    calls = []
    if sums is None and unverified_ok and "--yes" in args:
        args = (*args, "--allow-unverified")        # most tests are about other things: let them use a release that has no checksum
    data = archive(files)
    # when a checksum is published the archive comes from the release asset; the tag archive then holds DIFFERENT (wrong) content, so a test notices the wrong source
    tag_data = data if sums is None else archive({**files, "docs/GUARDS.md": b"FROM THE TAG ARCHIVE, SHOULD NOT BE INSTALLED\n"})
    update.resolve_release = lambda: (version, "https://example.invalid/x.tar.gz")
    def fake_fetch(url, limit=update.MAX_BYTES):
        if url.endswith(".sha256"):
            if sums is None:
                raise update.urllib.error.HTTPError(url, 404, "Not Found", {}, None)
            name = f"guarded-opencode-{version}.tar.gz"
            return (update.hashlib.sha256(data).hexdigest() + f"  {name}\n" if sums == "good" else sums.replace("NAME", name)).encode()
        calls.append(url)
        return data if "releases/download" in url else tag_data
    update.fetch = fake_fetch
    class Stdin:   # a stand-in for stdin that says whether it is a terminal, whatever the test is run from
        def isatty(self): return tty
    saved_stdin = update.sys.stdin
    update.sys.stdin, update.input = Stdin(), lambda prompt: answer
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            return dies(update.main, ["--root", str(root), *args]), calls
    finally:
        update.sys.stdin = saved_stdin
        update.__dict__.pop("input", None)


# --- reading the archive ---
tree = update.read_tree(archive(REQ))
check("a normal release is read", set(tree) == set(REQ) and tree["guarded"][1] and not tree["VERSION"][1])
bad = {
    "path with ..": archive(REQ, extra=[(tarfile.TarInfo("guarded-opencode-0.2.0/../../evil"), b"x")]),
    "absolute path": archive(REQ, extra=[(tarfile.TarInfo("/tmp/evil"), b"x")]),
    "symlink": archive(REQ, extra=[link("guarded-opencode-0.2.0/docs-link")]),
    "second top folder": archive(REQ, extra=[(tarfile.TarInfo("other/file"), b"x")]),
    "not an archive": b"hello",
}
for name, blob in bad.items():
    msg = dies(update.read_tree, blob)
    check(f"refused: {name}", msg is not None and msg.startswith("guarded update:"), msg)
update.MAX_UNPACKED = 100
check("refused: unpacked size over the cap", dies(update.read_tree, archive({**REQ, "big.bin": b"0" * 500})) is not None)
update.MAX_UNPACKED = 50 * 1024 * 1024
update.MAX_MEMBERS = 3
check("refused: too many files", dies(update.read_tree, archive(REQ)) is not None)
update.MAX_MEMBERS = 1000
flood = [(tarfile.TarInfo(f"guarded-opencode-0.2.0/d{i}"), None) for i in range(1500)]
for ti, _ in flood:
    ti.type = tarfile.DIRTYPE
check("refused: a flood of directory entries", dies(update.read_tree, archive(REQ, extra=flood)) is not None)

# --- downloads ---
try:
    update.fetch("http://example.com/x.tar.gz")
    check("refused: http:// address", False)
except ValueError:
    check("refused: http:// address", True)
class FakeResponse:
    def __init__(self, url): self.url = url
    def geturl(self): return self.url
    def read(self, n): return b"x"
    def __enter__(self): return self
    def __exit__(self, *a): return False
real_opener = update.OPENER
class FakeOpener:
    def open(self, req, timeout=None): return FakeResponse("http://elsewhere.example/x")
update.OPENER = FakeOpener()
try:
    update.fetch("https://github.com/x")
    check("refused: a download that ended on http://", False)
except ValueError:
    check("refused: a download that ended on http://", True)
finally:
    update.OPENER = real_opener
req = update.urllib.request.Request("https://github.com/x")
handler = update.HttpsOnlyRedirects()
try:
    handler.redirect_request(req, None, 302, "Found", {}, "http://elsewhere.example/x")
    check("refused: a redirect to http:// before it is requested", False)
except update.urllib.error.HTTPError as e:
    check("refused: a redirect to http:// before it is requested", "non-https" in str(e.reason))
check("a redirect to https:// is allowed", handler.redirect_request(req, None, 302, "Found", {}, "https://codeload.github.com/x") is not None)
real_fetch = update.fetch
def not_found(url, limit=update.MAX_BYTES): raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
update.fetch = not_found
msg = dies(update.resolve_release)
update.fetch = real_fetch
check("a 404 from GitHub is not called 'no release' only", msg is not None and "404" in msg and "renamed" in msg, msg)
full = archive(REQ)
check("refused: a truncated download gives a plain message", (dies(update.read_tree, full[: len(full) // 2]) or "").startswith("guarded update:"))
check("version numbers compare as numbers", update.parse_version("0.10.0") > update.parse_version("0.9.0") and update.parse_version("x") is None)

# --- applying ---
root = installed(**{"docs/GUARDS.md": b"old\n"})
new = {**REQ, "docs/GUARDS.md": b"new\n", "docs/PRIVACY.md": b"added\n"}
changes = update.plan(root, update.read_tree(archive(new)))
check("plan lists changed and new files", changes == [("VERSION", "changed"), ("docs/GUARDS.md", "changed"), ("docs/PRIVACY.md", "new")], changes)
msg, calls = run_main(root, new)
check("update applies the release", msg is None and (root / "docs/GUARDS.md").read_bytes() == b"new\n" and (root / "VERSION").read_text() == "0.2.0\n" and (root / "guarded").stat().st_mode & 0o111)
msg, calls = run_main(root, new)
check("running it again says up to date and downloads nothing", msg is None and calls == [])
root = installed("0.3.0")
msg, calls = run_main(root, new)
check("a newer install is never downgraded", msg is None and calls == [] and (root / "VERSION").read_text() == "0.3.0\n")

# --- a failed write must not leave the new VERSION behind (the next run has to retry), and replaced files are saved first ---
root = installed(**{"docs/GUARDS.md": b"old\n", "config/allow.txt": b"my own pattern\n"})
rel_new = {**new, "config/allow.txt": b"default pattern\n"}
real_replace = update.os.replace
def failing(src, dst):
    if pathlib.Path(dst).name == "PRIVACY.md":
        raise OSError("disk full")
    return real_replace(src, dst)
update.os.replace = failing
try:
    msg, _ = run_main(root, rel_new)
finally:
    update.os.replace = real_replace
check("a failing write is reported plainly, with the backup folder", msg is not None and "stopped partway" in msg and ".update-backup" in msg, msg)
check("after a failed write VERSION is still the old one", (root / "VERSION").read_text() == "0.1.0\n")
msg, calls = run_main(root, rel_new)
check("the next run repairs it", msg is None and len(calls) == 1 and (root / "VERSION").read_text() == "0.2.0\n" and (root / "docs/PRIVACY.md").exists())
saved = sorted((root / ".update-backup").glob("*/config/allow.txt"))
check("a replaced file is saved first, with your edit in it", len(saved) >= 1 and saved[-1].read_bytes() == b"my own pattern\n" and (root / "config/allow.txt").read_bytes() == b"default pattern\n")
check("a brand new file is not in the backup", not list((root / ".update-backup").glob("*/docs/PRIVACY.md")))

# --- refusing ---
root = installed()
msg, _ = run_main(root, {**REQ, "VERSION": b"0.1.9\n"})
check("refused: VERSION does not match the release tag", msg is not None and "inconsistent" in msg and (root / "VERSION").read_text() == "0.1.0\n", msg)
msg, _ = run_main(root, {k: v for k, v in REQ.items() if k != "config/base.jsonc"})
check("refused: archive missing a required file", msg is not None and "does not look like" in msg, msg)
msg, _ = run_main(root, new, args=("--check",))
check("--check changes nothing (and says an update is available: status 10)", msg == 10 and (root / "VERSION").read_text() == "0.1.0\n", msg)
msg, _ = run_main(root, new, args=())
check("no terminal and no --yes: refuses to write", msg is not None and "not a terminal" in msg and (root / "VERSION").read_text() == "0.1.0\n", msg)
msg, _ = run_main(root, new, args=(), tty=True, answer="n")
check("answering n changes nothing", msg is None and (root / "VERSION").read_text() == "0.1.0\n")
msg, _ = run_main(root, new, args=(), tty=True, answer="y")
check("answering y applies it", msg is None and (root / "VERSION").read_text() == "0.2.0\n")

# --- a destination that is a link pointing outside: nothing may be written, not even the files before it ---
root = installed(**{"docs/GUARDS.md": b"old\n"})
outside = pathlib.Path(tempfile.mkdtemp())
(root / "docs/PRIVACY.md").symlink_to(outside / "target")
msg, _ = run_main(root, new)
check("refused: a link that leaves the folder, with nothing written", msg is not None and "symbolic link" in msg and (root / "docs/GUARDS.md").read_bytes() == b"old\n" and not (outside / "target").exists(), msg)

# --- odd installed versions ---
root = installed("0.3.0-dev")
msg, calls = run_main(root, new)
check("refused: a VERSION that cannot be compared (0.3.0-dev)", msg is not None and "not a plain release number" in msg and calls == [] and (root / "VERSION").read_text() == "0.3.0-dev\n", msg)
root = installed()
(root / "VERSION").unlink()
msg, _ = run_main(root, new)
check("an install with no VERSION file (older copy) can be updated", msg is None and (root / "VERSION").read_text() == "0.2.0\n")

# --- a broken connection mid-download is a plain message ---
root = installed()
update.resolve_release = lambda: ("0.2.0", "https://example.invalid/x.tar.gz")
def cut_off(url, limit=update.MAX_BYTES): raise http.client.IncompleteRead(b"ab")
update.fetch = cut_off
with contextlib.redirect_stdout(io.StringIO()):
    msg = dies(update.main, ["--root", str(root), "--yes"])
check("a connection cut off mid-download is a plain message", msg is not None and msg.startswith("guarded update:") and "could not download" in msg, msg)

# --- backups: two updates in the same second keep separate folders ---
root = installed("0.1.0", **{"config/allow.txt": b"first\n"})
rel_files = update.read_tree(archive({**REQ, "config/allow.txt": b"second\n"}))
real_strftime = update.time.strftime
update.time.strftime = lambda fmt: "20260101-000000"
try:
    b1 = update.apply_changes(root, rel_files, update.plan(root, rel_files))
    (root / "config/allow.txt").write_bytes(b"edited again\n")
    b2 = update.apply_changes(root, rel_files, update.plan(root, rel_files))
finally:
    update.time.strftime = real_strftime
check("two updates in the same second keep separate backups", b1 != b2 and (b1 / "config/allow.txt").read_bytes() == b"first\n" and (b2 / "config/allow.txt").read_bytes() == b"edited again\n")

# --- the backup folder: a link is refused before anything is written, and the folder is reserved atomically ---
root = installed("0.1.0", **{"config/allow.txt": b"mine\n"})
outside = pathlib.Path(tempfile.mkdtemp())
(root / ".update-backup").symlink_to(outside)
msg, calls = run_main(root, {**new, "config/allow.txt": b"theirs\n"})
check("refused: .update-backup is a link, nothing written", msg is not None and "symbolic link" in msg and (root / "VERSION").read_text() == "0.1.0\n" and not list(outside.iterdir()), msg)
root = installed()
real_mkdir = pathlib.Path.mkdir
seen = []
def racing_mkdir(self, *a, **k):    # another run grabs the first name just before we do
    if self.parent.name == ".update-backup" and not seen:
        seen.append(1); real_mkdir(self, *a, **k); raise FileExistsError(str(self))
    return real_mkdir(self, *a, **k)
pathlib.Path.mkdir = racing_mkdir
update.time.strftime = lambda fmt: "20260101-000001"
try:
    got = update.new_backup_dir(root)
finally:
    pathlib.Path.mkdir = real_mkdir
    update.time.strftime = real_strftime
check("a backup folder lost to a racing run is not reused", got.name == "20260101-000001-2" and got.is_dir(), got.name)

# --- file names that could fake the list, and the interactive prompt ---
check("refused: a file name with a line break", dies(update.read_tree, archive({**REQ, "docs/x\n  changed  guarded": b"x"})) is not None)
check("refused: a file name with an escape code", dies(update.read_tree, archive({**REQ, "docs/x\x1b[1A": b"x"})) is not None)
big = archive({**REQ, "docs/big.txt": b"0" * (update.MAX_UNPACKED + 1024)})
check("refused: a download that unpacks to far too much", (dies(update.read_tree, big) or "").startswith("guarded update:"))
root = installed()
real_replace2 = update.os.replace
def interrupted(src, dst):
    raise KeyboardInterrupt()
update.os.replace = interrupted
try:
    msg, _ = run_main(root, new)
finally:
    update.os.replace = real_replace2
check("an interrupt during the first replace never claims nothing changed", msg is not None and "Nothing was changed" not in msg and (root / "VERSION").read_text() == "0.1.0\n", msg)
root = installed()
update.tempfile.mkstemp, real_mkstemp = (lambda **k: (_ for _ in ()).throw(OSError("read-only"))), update.tempfile.mkstemp
try:
    msg, _ = run_main(root, new)
finally:
    update.tempfile.mkstemp = real_mkstemp
check("a failure before any file is replaced says nothing was changed", msg is not None and "Nothing was changed" in msg, msg)
root = installed()
count = [0]
def interrupted_second(src, dst):
    count[0] += 1
    if count[0] == 2:
        raise KeyboardInterrupt()
    return real_replace2(src, dst)
update.os.replace = interrupted_second
try:
    msg, _ = run_main(root, new)
finally:
    update.os.replace = real_replace2
check("an interrupt partway gives the run-it-again advice", msg is not None and "stopped partway" in msg and "again" in msg and (root / "VERSION").read_text() == "0.1.0\n", msg)
root = installed(**{"config/allow.txt": b"x\n"})
upd = update.read_tree(archive({**REQ, "config/allow.txt": b"y\n"}))
stale = [("config/allow.txt", "new")]       # listed as new, but the file exists by the time we write
b = update.apply_changes(root, upd, stale)
check("a file that appeared after the list was shown is still backed up", b is not None and (b / "config/allow.txt").read_bytes() == b"x\n")
import shutil, subprocess
src = pathlib.Path(update.__file__).resolve().parent.parent
fixture = pathlib.Path(tempfile.mkdtemp()).resolve()
shutil.copy2(src / "guarded", fixture / "guarded")
(fixture / "bin").mkdir()
shutil.copy2(src / "bin" / "update.py", fixture / "bin" / "update.py")
(fixture / ".git").mkdir()    # looks like a git clone, so the updater stops before any release lookup (no network needed)
decoy = pathlib.Path(tempfile.mkdtemp()).resolve()
(decoy / ".git").mkdir()      # if the launcher ever honors --root, this path shows up in the output
res = subprocess.run([str(fixture / "guarded"), "update", "--root", str(decoy), "--check"], capture_output=True, text=True, timeout=60)
check("the launcher always uses its own folder, whatever --root is passed", str(decoy) not in res.stdout + res.stderr and str(fixture) in res.stdout + res.stderr, res.stdout + res.stderr)
root = installed()
msg2, calls2 = run_main(root, new, args=(), tty=True, answer="")
check("an empty answer at the prompt cancels and changes nothing", msg2 is None and (root / "VERSION").read_text() == "0.1.0\n" and len(calls2) == 1)
root = installed()
msg2, _ = run_main(root, new, args=(), tty=True, answer="y")
check("answering y at the prompt applies it", msg2 is None and (root / "VERSION").read_text() == "0.2.0\n")

# --- one update at a time, and an interrupt in the middle of the first replace is not called 'nothing changed' ---
import fcntl
root = installed()
holder = open(root / ".update-lock", "w")
fcntl.flock(holder, fcntl.LOCK_EX)
msg, _ = run_main(root, new)
check("refused: another update holds the lock", msg is not None and "already running" in msg and (root / "VERSION").read_text() == "0.1.0\n", msg)
holder.close()
msg, _ = run_main(root, new)
check("the lock is released afterwards", msg is None and (root / "VERSION").read_text() == "0.2.0\n", msg)
root = installed()
def replace_then_interrupt(src, dst):
    real_replace2(src, dst)
    raise KeyboardInterrupt()          # the file WAS replaced, then the interrupt arrived
update.os.replace = replace_then_interrupt
try:
    msg, _ = run_main(root, new)
finally:
    update.os.replace = real_replace2
check("an interrupt right after the first replace does not claim nothing changed", msg is not None and "Nothing was changed" not in msg and "again" in msg, msg)

# --- checksum ---
root = installed()
msg, calls = run_main(root, new, sums="good")
check("a correct published checksum lets the update through, from the release file", msg is None and (root / "VERSION").read_text() == "0.2.0\n" and len(calls) == 1 and "releases/download/v0.2.0/guarded-opencode-0.2.0.tar.gz" == calls[0].split("github.com/djhighmass/guarded-opencode/")[-1], calls)
check("... and what is installed comes from that file, not the tag archive", b"FROM THE TAG" not in (root / "docs/GUARDS.md").read_bytes())
good = update.hashlib.sha256(archive(new)).hexdigest()
for label, text in (("upper case", good.upper() + "  NAME\n"), ("binary mode (*name)", good + " *NAME\n"), ("CRLF line ends", good + "  NAME\r\n"),
                    ("several files, ours second", "0" * 64 + "  other.tar.gz\n" + good + "  NAME\n")):
    root = installed()
    msg, _ = run_main(root, new, sums=text)
    check(f"accepted checksum format: {label}", msg is None and (root / "VERSION").read_text() == "0.2.0\n", msg)
root = installed()
msg, calls = run_main(root, new, sums="0" * 64 + "  NAME\n")
check("refused: the download does not match the published checksum", msg is not None and "does not match" in msg and (root / "VERSION").read_text() == "0.1.0\n", msg)
for label, bad_sum in (("empty", ""), ("not hex", "zz" * 32 + "  NAME\n"), ("too short", "ab" * 10 + "  NAME\n"), ("63 digits", "a" * 63 + "  NAME\n"), ("65 digits", "a" * 65 + "  NAME\n"),
                       ("a sha-512 value", "a" * 128 + "  NAME\n"), ("for a different file", good + "  other.tar.gz\n" + good + "  third.tar.gz\n"),
                       ("a lone hash with no file name", good + "\n"), ("two lines for our file", good + "  NAME\n" + "0" * 64 + "  NAME\n"), ("two asterisks", good + " **NAME\n")):
    root = installed()
    msg, _ = run_main(root, new, sums=bad_sum)
    check(f"refused: a checksum file that is {label}", msg is not None and "exactly one SHA-256 line" in msg and (root / "VERSION").read_text() == "0.1.0\n", msg)
root = installed()
msg, calls = run_main(root, new)
check("no published checksum: with --allow-unverified it updates, from the tag archive", msg is None and calls == ["https://example.invalid/x.tar.gz"] and (root / "VERSION").read_text() == "0.2.0\n", calls)
root = installed()
msg, calls = run_main(root, new, unverified_ok=False)
check("refused: --yes alone will not install a release without a checksum", msg is not None and "--allow-unverified" in msg and calls == [] and (root / "VERSION").read_text() == "0.1.0\n", msg)
root = installed()
msg, calls = run_main(root, new, args=(), tty=True, answer="y")
check("at the prompt a release without a checksum can be installed (the list says it is unverified)", msg is None and len(calls) == 1 and (root / "VERSION").read_text() == "0.2.0\n", msg)
for code in (403, 429, 500):
    root = installed()
    update.resolve_release = lambda: ("0.2.0", "https://example.invalid/x.tar.gz")
    asked = []
    def checksum_error(url, limit=update.MAX_BYTES, code=code, asked=asked):
        asked.append(url)
        if url.endswith(".sha256"):
            raise update.urllib.error.HTTPError(url, code, "Error", {}, None)
        return archive(new)
    update.fetch = checksum_error
    with contextlib.redirect_stdout(io.StringIO()):
        msg = dies(update.main, ["--root", str(root), "--yes"])
    check(f"a {code} fetching the checksum stops the update (it is not treated as 'no checksum')", msg is not None and "could not download" in msg and (root / "VERSION").read_text() == "0.1.0\n" and len(asked) == 1, (msg, asked))
root = installed()
update.resolve_release = lambda: ("0.2.0", "https://example.invalid/x.tar.gz")
good_sum = update.hashlib.sha256(archive(new)).hexdigest() + "  guarded-opencode-0.2.0.tar.gz\n"
asked2 = []
def asset_missing(url, limit=update.MAX_BYTES):
    asked2.append(url)
    if url.endswith(".sha256"):
        return good_sum.encode()
    raise update.urllib.error.HTTPError(url, 404, "Not Found", {}, None)    # checksum published, archive file missing: must NOT fall back to the unverified tag archive
update.fetch = asset_missing
with contextlib.redirect_stdout(io.StringIO()):
    msg = dies(update.main, ["--root", str(root), "--yes"])
check("refused: a checksum is published but its archive file is missing (no fallback)", msg is not None and "could not download" in msg and (root / "VERSION").read_text() == "0.1.0\n" and len(asked2) == 2 and not any("archive/refs/tags" in u or "example.invalid" in u for u in asked2), (msg, asked2))
# the REAL fetch path: a 404 on the checksum, reached through the real opener, is "no checksum" and nothing else
class Opener404:
    def open(self, req, timeout=None):
        if req.full_url.endswith(".sha256"):
            raise update.urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        return FakeResponse("https://codeload.github.com/x")
update.OPENER = Opener404()
update.fetch = real_fetch
try:
    with contextlib.redirect_stdout(io.StringIO()):
        data_, verified_ = update.download_release("0.2.0", "https://github.com/x/tag.tar.gz", allow_unverified=True)
        msg404 = dies(update.download_release, "0.2.0", "https://github.com/x/tag.tar.gz")
finally:
    update.OPENER = real_opener
check("the real fetch: a 404 on the checksum means 'unverified', allowed only with consent", verified_ is False and msg404 is not None and "--allow-unverified" in msg404, msg404)
huge = []
def capped(url, limit=update.MAX_BYTES):
    huge.append(limit)
    return b"a" * 10
update.fetch = capped
try:
    with contextlib.redirect_stdout(io.StringIO()):
        update.download_release("0.2.0", "https://example.invalid/x.tar.gz")
except SystemExit:
    pass
check("the checksum file is fetched with a small size cap", huge and huge[0] <= 4096, huge)
class Endless:       # a server that sends 5000 bytes: fine for the archive limit, too big for a 4096-byte limit
    def geturl(self): return "https://github.com/x"
    def read(self, n): return b"a" * min(n, 5000)
    def __enter__(self): return self
    def __exit__(self, *a): return False
class EndlessOpener:
    def open(self, req, timeout=None): return Endless()
update.OPENER = EndlessOpener()
try:
    real_fetch("https://github.com/x", limit=4096)
    check("the real fetch enforces a size limit", False)
except ValueError:
    check("the real fetch enforces a size limit", True)
finally:
    update.OPENER = real_opener

# --- latest release: the API limit fallback, and --check exit codes ---
TAG_URL = "https://github.com/djhighmass/guarded-opencode/releases/tag/"
class PageOpener:
    def __init__(self, final=None, error=None): self.final, self.error, self.asked = final, error, []
    def open(self, req, timeout=None):
        self.asked.append(req.full_url)
        if self.error: raise self.error
        return FakeResponse(self.final)
def api_error(code):
    def f(url, limit=update.MAX_BYTES): raise update.urllib.error.HTTPError(url, code, "x", {}, None)
    return f
def resolve_with(api, opener):
    update.fetch, update.OPENER = api, opener
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                return real_resolve(), None
            except SystemExit as e:
                return None, str(e.code)
    finally:
        update.fetch, update.OPENER = real_fetch, real_opener
for code in (403, 429):
    op = PageOpener(TAG_URL + "v0.2.0")
    got, msg = resolve_with(api_error(code), op)
    check(f"API refuses with {code}: the latest tag is read from the releases page", got == ("0.2.0", "https://github.com/djhighmass/guarded-opencode/archive/refs/tags/v0.2.0.tar.gz") and op.asked == [update.LATEST_PAGE], (got, msg, op.asked))
for label, final, words in (("a release page of another repository", "https://github.com/evil/repo/releases/tag/v9.9.9", "unexpected address"),
                            ("no release at all (the list page)", "https://github.com/djhighmass/guarded-opencode/releases", "no release"),
                            ("a tag that is not a plain version", TAG_URL + "v1.0.0-rc1", "unexpected address"),
                            ("plain http", "http://github.com/djhighmass/guarded-opencode/releases/tag/v0.2.0", "unexpected address")):
    got, msg = resolve_with(api_error(403), PageOpener(final))
    check(f"refused after an API limit: the page says {label}", got is None and isinstance(msg, str) and words in msg and "Nothing was changed" in msg, (got, msg))
got, msg = resolve_with(api_error(403), PageOpener(error=update.urllib.error.URLError("offline")))
check("API limit and the releases page unreachable: a plain message, nothing guessed", got is None and msg is not None and "try again later" in msg, (got, msg))
for code in (500, 502):
    op = PageOpener(TAG_URL + "v0.2.0")
    got, msg = resolve_with(api_error(code), op)
    check(f"a {code} from the API does NOT fall back to the page", got is None and msg is not None and op.asked == [], (got, msg, op.asked))
op = PageOpener(TAG_URL + "v0.2.0")
got, msg = resolve_with(api_error(404), op)
check("a 404 from the API still says no release / renamed, and does not fall back", got is None and "404" in (msg or "") and op.asked == [], (got, msg))
root = installed()
msg, calls = run_main(root, new, args=("--check",))
check("--check with an update available exits with status 10 and changes nothing", msg == 10 and (root / "VERSION").read_text() == "0.1.0\n", msg)
root = installed("0.2.0")
msg, calls = run_main(root, new, args=("--check",))
check("--check when up to date exits normally (0)", msg is None and calls == [], msg)
root = installed()
msg, _ = run_main(root, new, args=("--check",), sums="0" * 64 + "  NAME\n")
check("--check with a failure exits with a message (status 1), not 10", isinstance(msg, str) and "does not match" in msg, msg)
root = installed()
msg, _ = run_main(root, new)
check("without --check an available update is applied and exits normally", msg is None and (root / "VERSION").read_text() == "0.2.0\n", msg)

root = installed()
msg, calls = run_main(root, new, args=("--check", "--yes"), unverified_ok=False)
check("--check --yes on a release without a checksum still reaches status 10 (--check writes nothing)", msg == 10 and (root / "VERSION").read_text() == "0.1.0\n", msg)
root = installed()
msg, calls = run_main(root, new, args=("--yes",), unverified_ok=False)
check("... while --yes alone (which would write) is still refused", isinstance(msg, str) and "--allow-unverified" in msg, msg)

# the REAL opener (with our https-only redirect handler) following a real 302 from a stand-in network layer
class FakeNet(update.urllib.request.HTTPSHandler):
    def __init__(self, routes): super().__init__(); self.routes = routes; self.seen = []
    def https_open(self, req):
        self.seen.append(req.full_url)
        kind, where = self.routes.get(req.full_url, ("200", None))
        hdrs = update.http.client.HTTPMessage()
        if kind == "302":
            hdrs["Location"] = where
        resp = update.urllib.response.addinfourl(io.BytesIO(b"<html></html>"), hdrs, req.full_url, int(kind))
        resp.msg = "Found" if kind == "302" else "OK"
        return resp
def page_through_real_opener(routes):
    net = FakeNet(routes)
    saved = update.OPENER
    update.OPENER = update.urllib.request.build_opener(update.HttpsOnlyRedirects, net)
    try:
        return update.latest_tag_from_page(), None, net.seen
    except (ValueError, OSError) as e:
        return None, e, net.seen
    finally:
        update.OPENER = saved
tag, err, seen = page_through_real_opener({update.LATEST_PAGE: ("302", TAG_URL + "v0.3.1")})
check("the real opener follows the releases page redirect to the tag page", tag == "v0.3.1" and seen == [update.LATEST_PAGE, TAG_URL + "v0.3.1"], (tag, err, seen))
tag, err, seen = page_through_real_opener({update.LATEST_PAGE: ("302", "http://github.com/djhighmass/guarded-opencode/releases/tag/v0.3.1")})
check("the real opener refuses a redirect to http:// before requesting it", tag is None and err is not None and seen == [update.LATEST_PAGE], (tag, err, seen))
tag, err, seen = page_through_real_opener({update.LATEST_PAGE: ("302", "https://github.com/djhighmass/guarded-opencode/releases")})
check("the real opener: a repository with no release ends on the list page and says so", tag is None and "no release" in str(err), (tag, err))

# --- file modes: only a missing exec bit on an executable counts, and other modes are kept ---
root = installed("0.2.0")
for name in REQ:
    (root / name).chmod(0o644)       # as after unzipping: no exec bits anywhere
mode_files = update.read_tree(archive({**REQ, "config/base.jsonc": b"changed\n"}))
(root / "config/base.jsonc").chmod(0o640)
check("a missing exec bit is a difference only for the launcher", update.plan(root, mode_files) == [("config/base.jsonc", "changed"), ("guarded", "changed")], update.plan(root, mode_files))
update.apply_changes(root, mode_files, update.plan(root, mode_files))
check("the launcher gets its exec bit and other files keep their mode", bool((root / "guarded").stat().st_mode & 0o111) and (root / "config/base.jsonc").stat().st_mode & 0o777 == 0o640)

# --- a git clone is left alone ---
root = installed()
(root / ".git").mkdir()
msg, calls = run_main(root, new)
check("a git clone is not touched", msg is None and calls == [] and (root / "VERSION").read_text() == "0.1.0\n")

print("\nFAIL: " + ", ".join(failures) if failures else "\nPASS: all update tests passed.")
sys.exit(1 if failures else 0)
