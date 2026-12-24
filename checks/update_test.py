#!/usr/bin/env python3
"""Tests for `guarded update` (bin/update.sh). No network: a fake `curl` first on PATH serves fixture files. Run: python3 -I checks/update_test.py"""
import gzip, hashlib, io, os, pathlib, pty, shlex, shutil, subprocess, sys, tarfile, tempfile, time

REPO = pathlib.Path(__file__).resolve().parent.parent
TAG_PAGE = "https://github.com/djhighmass/guarded-opencode/releases/tag/"
FAKE_CURL = """# stands in for curl: logs every address, answers the "latest release" lookup from $FAKE_LATEST, serves files from $FAKE_DIR (key: tag/file name)
for a in "$@"; do url="$a"; done
echo "$url" >> "$FAKE_DIR/requests.log"
[[ "$1" == -q ]] || { echo "curl was run without -q first (a ~/.curlrc could then switch certificate checks off)" >&2; exit 2; }
if [[ " $* " == *"%{url_effective}"* ]]; then printf '%s' "$FAKE_LATEST"; exit 0; fi
while (( $# )); do [[ "$1" == --output ]] && out="$2"; shift; done
key="$(basename "$(dirname "$url")")/$(basename "$url")"
[[ -f "$FAKE_DIR/$key" ]] || { echo "curl: (22) The requested URL returned error: 404" >&2; exit 22; }
cp "$FAKE_DIR/$key" "$out"
"""
def tmp():
    """A fresh folder for the test world. Not under a system folder (on macOS $TMPDIR is under /private/var), and /tmp may not exist (Termux)."""
    for base in ("/tmp", os.environ.get("TMPDIR"), os.path.expanduser("~")):
        if base and os.path.isdir(base) and os.access(base, os.W_OK) and not os.path.realpath(base).startswith(("/private/etc", "/private/var", "/var/")):
            return pathlib.Path(tempfile.mkdtemp(prefix="update-test-", dir=base)).resolve()
    raise SystemExit("no writable folder outside the system folders for the tests")
failures = []
def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else "  " + detail))
    if not ok:
        failures.append(name)

REAL = {"guarded": (REPO / "guarded").read_bytes(), "bin/update.sh": (REPO / "bin/update.sh").read_bytes()}   # the real scripts: a second update runs the first one's result
EXEC = tuple(REAL)
RELEASE_FILES = {**REAL, "bin/render.py": b"new render\n",
                 "config/base.jsonc": b"new base\n", "config/new.txt": b"only in the release\n"}
def tarball(ver, files=None, top=None, extra=None, drop=()):
    """A release archive like `git archive` makes. extra: [(member name, tar type, link target or None, bytes)]."""
    files = {k: v for k, v in {**RELEASE_FILES, "VERSION": f"{ver}\n".encode(), **(files or {})}.items() if k not in drop}
    top = top or f"guarded-opencode-{ver}"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for rel, data in sorted(files.items()):
            ti = tarfile.TarInfo(f"{top}/{rel}"); ti.size = len(data); ti.mode = 0o755 if rel in EXEC else 0o644
            tf.addfile(ti, io.BytesIO(data))
        for name, typ, link, data in extra or []:
            ti = tarfile.TarInfo(name); ti.type = typ; ti.size = len(data); ti.mode = 0o644
            if link: ti.linkname = link
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()

def bad(member, typ, link):
    """A release with one extra, unwanted member."""
    return tarball("0.2.0", extra=[(member, typ, link, b"x" if typ == tarfile.REGTYPE else b"")])

class Env:
    """A temp world: an installed copy at work/guarded-opencode, and a fake GitHub with one release."""
    def __init__(self, have="0.1.0", latest="0.2.0", archive=None, sumtext="auto", sumfile=True, work="work"):
        self.tmp = tmp()
        self.work = self.tmp / work; self.root = self.work / "guarded-opencode"
        for rel, data in {**REAL, "bin/render.py": b"old render\n",
                          "config/base.jsonc": b"old base, edited by the user\n", "config/allow.txt": b"my allow list\n", "VERSION": f"{have}\n".encode()}.items():
            (self.root / rel).parent.mkdir(parents=True, exist_ok=True); (self.root / rel).write_bytes(data)
        for rel in EXEC: (self.root / rel).chmod(0o755)
        self.fake = self.tmp / "fake"; (self.fake / f"v{latest}").mkdir(parents=True)
        self.bin = self.tmp / "bin"; self.bin.mkdir(); self.shim("curl", FAKE_CURL)
        self.latest_url = TAG_PAGE + f"v{latest}"
        self.archive = archive if archive is not None else tarball(latest)
        name = f"guarded-opencode-{latest}.tar.gz"
        (self.fake / f"v{latest}" / name).write_bytes(self.archive)
        if sumfile:
            text = f"{hashlib.sha256(self.archive).hexdigest()}  {name}\n" if sumtext == "auto" else sumtext
            (self.fake / f"v{latest}" / (name + ".sha256")).write_text(text)
    def shim(self, name, body):
        """A fake command, first on PATH."""
        (self.bin / name).write_text("#!/usr/bin/env bash\n" + body + "\n"); (self.bin / name).chmod(0o755)
    def env(self):
        env = {k: v for k, v in os.environ.items() if k != "GUARDED_STATE"}   # the developer's own settings folder must not leak into the tests
        env.update(PATH=f"{self.bin}:{os.environ['PATH']}", FAKE_DIR=str(self.fake), FAKE_LATEST=self.latest_url, **getattr(self, "extra_env", {}))
        return env
    def run(self, *args, via_launcher=False, answer=None):
        cmd = [str(self.root / "guarded"), "update", *args] if via_launcher else ["bash", str(self.root / "bin/update.sh"), *args]
        if answer is None:
            r = subprocess.run(cmd, env=self.env(), capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60)
            return r.returncode, r.stdout + r.stderr
        master, slave = pty.openpty()          # a real terminal, so the prompt appears
        p = subprocess.Popen(cmd, env=self.env(), stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        os.close(slave); os.write(master, (answer + "\n").encode())
        out, _ = p.communicate(timeout=60); os.close(master)
        return p.returncode, out
    def requests(self):
        f = self.fake / "requests.log"
        return f.read_text().splitlines() if f.exists() else []
    def downloaded_archive(self): return any(u.endswith(".tar.gz") for u in self.requests())
    def read(self, rel): return (self.root / rel).read_text()
    def untouched(self):
        return self.read("bin/render.py") == "old render\n" and not (self.root / "config/new.txt").exists() and not (self.root / ".update-backup").exists()
    def leftovers(self): return [p.name for p in self.work.iterdir() if p.name.startswith(".guarded-update.")]
    def close(self): shutil.rmtree(self.tmp, ignore_errors=True)
    def __enter__(self): return self
    def __exit__(self, *exc): self.close()

def refused(name, env, *args, expect=""):
    with env:
        code, out = env.run(*args)
        check(name, code == 1 and expect in out and env.untouched() and not env.leftovers(), f"exit {code}, untouched={env.untouched()}, leftovers={env.leftovers()}: {out[-300:]}")

# --- the basic outcomes ---
with Env() as e:
    e.shim("date", "echo 20261212-120000")   # a clock stuck at one second: the backup names must still differ
    code, out = e.run("--yes")
    backups = sorted((e.root / ".update-backup").iterdir()) if (e.root / ".update-backup").exists() else []
    check("--yes: installs the release (files replaced, new file added, VERSION new)", code == 0 and e.read("VERSION") == "0.2.0\n" and e.read("bin/render.py") == "new render\n" and e.read("config/new.txt") == "only in the release\n", f"{code} {out[-300:]}")
    check("--yes: the whole old folder is kept in .update-backup/<time>/ (your edited copy, and files the release does not have)", len(backups) == 1 and (backups[0] / "config/base.jsonc").read_text() == "old base, edited by the user\n" and (backups[0] / "config/allow.txt").read_text() == "my allow list\n" and (backups[0] / "VERSION").read_text() == "0.1.0\n")
    check("--yes: the backup folder is private (mode 700)", (e.root / ".update-backup").stat().st_mode & 0o777 == 0o700)
    check("--yes: the list says what is new and what changed", "changed  config/base.jsonc" in out and "new      config/new.txt" in out and not (e.root / "config/allow.txt").exists(), out)
    check("--yes: the closing hint names the launcher by its full path", f"Next: run  {e.root}/guarded check" in out, out)
    check("--yes: the exec bit is kept and no staging folder is left behind", os.access(e.root / "guarded", os.X_OK) and not e.leftovers())
    (e.root / "VERSION").write_text("0.1.9\n")   # pretend we are older again: a second update, with the clock at the same second as the first
    first = backups[0].name
    code2, out2 = e.run("--yes")
    names = sorted(p.name for p in (e.root / ".update-backup").iterdir())
    check("a second update, in the same second, keeps the earlier backup beside the new one (distinct names, no nesting)", code2 == 0 and len(names) == 2 and first in names and not any((e.root / ".update-backup" / n / ".update-backup").exists() for n in names), f"{code2} {names} {out2[-200:]}")

with Env() as e:
    code, out = e.run("--check")
    check("--check: exit 10, downloads nothing, changes nothing", code == 10 and not e.downloaded_archive() and e.untouched(), f"{code} {out}")

with Env(have="0.2.0") as e:
    code, out = e.run("--yes")
    check("up to date: exit 0, nothing downloaded", code == 0 and "Already up to date" in out and not e.downloaded_archive(), out)

with Env(have="0.3.0") as e:
    code, out = e.run("--check")
    check("installed version newer than the latest release: exit 0 and says so", code == 0 and "newer than the latest release" in out, out)
with Env(have="0.9.0", latest="0.10.0") as e:
    code, out = e.run("--check"); check("0.10.0 is newer than 0.9.0 (the other way round)", code == 10, out)

with Env() as e:
    code, out = e.run("--check", via_launcher=True)
    check("`guarded update --check` goes through the launcher", code == 10 and "Latest release: 0.2.0" in out, out)

# --- checksum file spelling ---
with Env(sumtext="auto") as e:
    name = "guarded-opencode-0.2.0.tar.gz"
    (e.fake / "v0.2.0" / (name + ".sha256")).write_text(hashlib.sha256(e.archive).hexdigest().upper() + "  " + name + "\r\n")
    code, out = e.run("--yes"); check("a checksum file with capital letters and Windows line ends is accepted", code == 0 and e.read("VERSION") == "0.2.0\n", out)

# --- a signal in the middle of the swap must never delete the old folder ---
FAKE_MV = """command -p mv "$@" || exit $?
for a in "$@"; do if [[ "$a" == */.update-backup/* ]]; then : > "$FAKE_DIR/mv-done"; sleep 0.5; fi; done
"""
with Env(work="Pat's tools") as e:      # a quote in the path
    e.shim("mv", FAKE_MV)
    p = subprocess.Popen(["bash", str(e.root / "bin/update.sh"), "--yes"], env=e.env(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, stdin=subprocess.DEVNULL)
    for _ in range(100):
        if (e.fake / "mv-done").exists(): break
        time.sleep(0.1)
    p.terminate(); out, _ = p.communicate(timeout=30)
    kept = [f for f in e.work.rglob("allow.txt")]
    check("a signal right after the old folder was moved away: it is kept, and the message says where", p.returncode == 130 and len(kept) == 1 and kept[0].read_text() == "my allow list\n" and "Your previous folder is at" in out, f"{p.returncode} {kept} {out[-300:]}")
    mv = [l for l in out.splitlines() if l.strip().startswith("mv ")]
    check("the printed recovery command is a valid shell command that moves the kept folder back", len(mv) == 1 and shlex.split(mv[0]) == ["mv", str(kept[0].parents[1]), str(e.root)], f"{mv} {kept}")

# --- hostile inputs: a sparse file, a settings folder inside the install folder, a symlinked backup folder ---
def sparse_archive(mode000):      # tiny in the archive, 100 MB once unpacked (the tar-stream size check does not see it); mode000: the big file is also unreadable
    with tempfile.TemporaryDirectory() as d:
        src = pathlib.Path(d) / "guarded-opencode-0.2.0"; src.mkdir()
        for rel, data in {**RELEASE_FILES, "VERSION": b"0.2.0\n"}.items():
            (src / rel).parent.mkdir(parents=True, exist_ok=True); (src / rel).write_bytes(data)
        with open(src / "bin/render.py", "wb") as f: f.truncate(100 * 1024 * 1024)
        out = str(pathlib.Path(d) / "a.tar")
        tar = ["tar", "--sparse", "-C", d]
        steps = [tar + ["-cf", out, "--exclude=bin/render.py", "guarded-opencode-0.2.0"], tar + ["-rf", out, "--mode=a-rwx", "guarded-opencode-0.2.0/bin/render.py"]] if mode000 else [tar + ["-cf", out, "guarded-opencode-0.2.0"]]
        if any(subprocess.run(c, capture_output=True).returncode for c in steps): return None
        return gzip.compress(pathlib.Path(out).read_bytes())
for mode000, label in ((False, "a sparse file that unpacks to 100 MB"), (True, "an unreadable (mode 000) sparse file that unpacks to 100 MB")):
    sparse = sparse_archive(mode000)
    if sparse is None: print("skip  the sparse-file test (this tar has no --sparse or --mode)")
    else: refused(label + ": refused", Env(archive=sparse), "--yes", expect="than expected")   # either size check may be the one that refuses it (a filesystem without holes stores the zeros in the archive)
with Env() as e:
    e.extra_env = {"GUARDED_STATE": str(e.root / "state")}; (e.root / "state").mkdir(); (e.root / "state/history").write_text("mine\n")
    code, out = e.run("--yes"); check("a settings folder inside the install folder: refused, and nothing moved", code == 1 and "settings folder" in out and (e.root / "state/history").read_text() == "mine\n" and e.untouched() and not e.downloaded_archive(), out)
with Env() as e:      # through the launcher, the updater is told the launcher's own settings folder (here from XDG_DATA_HOME, with no GUARDED_STATE set)
    e.extra_env = {"XDG_DATA_HOME": str(e.root / "xdg")}; (e.root / "xdg/guarded-opencode").mkdir(parents=True)
    code, out = e.run("--yes", via_launcher=True); check("through the launcher, a settings folder inside the install folder (from XDG_DATA_HOME): refused", code == 1 and "settings folder" in out and e.untouched() and not e.downloaded_archive(), out)
with Env() as e:
    e.extra_env = {"GUARDED_STATE": str(e.tmp / "elsewhere")}; (e.tmp / "elsewhere").mkdir()
    code, out = e.run("--yes"); check("a settings folder outside the install folder: no problem", code == 0 and e.read("VERSION") == "0.2.0\n", out)
with Env() as e:
    outside = e.tmp / "outside"; outside.mkdir(); (outside / "marker").write_text("x"); (e.root / ".update-backup").symlink_to(outside)
    code, out = e.run("--yes"); check("a symbolic-link .update-backup: refused, and the folder it points to is not touched", code == 1 and "symbolic link" in out and (outside / "marker").exists() and not e.downloaded_archive(), out)

with Env() as e:      # the settings folder is a link inside the install folder to a folder outside it: the link itself would be moved away
    outside = e.tmp / "outside"; outside.mkdir(); (outside / "history").write_text("mine\n"); (e.root / "state").symlink_to(outside)
    e.extra_env = {"GUARDED_STATE": str(e.root / "state")}
    code, out = e.run("--yes"); check("a settings folder that is a link inside the install folder: refused, nothing moved", code == 1 and "settings folder" in out and (e.root / "state").is_symlink() and e.untouched() and not e.downloaded_archive(), out)
with Env() as e:      # --check only looks, so it must still answer when the settings folder is where the swap would not be safe
    e.extra_env = {"GUARDED_STATE": str(e.root / "state")}; (e.root / "state").mkdir()
    code, out = e.run("--check"); check("--check still works with a settings folder inside the install folder", code == 10 and e.untouched(), out)

# --- a second update lands while the question is open ---
with Env() as e:
    e.shim("sort", f'echo 0.2.5 > "{e.root}/VERSION"\ncommand -p sort "$@"')   # runs just before the question: stands in for another update finishing meanwhile
    code, out = e.run(answer="y")
    check("the installed version changed while the question was open: refused, nothing moved", code == 1 and "changed while the question was open" in out and e.read("VERSION") == "0.2.5\n" and e.read("bin/render.py") == "old render\n" and not (e.root / ".update-backup").exists() and not e.leftovers(), out)

# --- the question ---
with Env() as e:
    code, out = e.run(); check("no terminal and no --yes: refuses to guess", code == 1 and "not a terminal" in out and e.untouched() and not e.leftovers(), out)
with Env() as e:
    code, out = e.run(answer=""); check("an empty answer is no", code == 0 and "Cancelled" in out and e.untouched(), out)
with Env() as e:
    code, out = e.run(answer="y"); check("answering y: installs", code == 0 and e.read("VERSION") == "0.2.0\n", out)

# --- things that must be refused (the install stays as it was and no staging folder is left) ---
refused("no checksum file: refused", Env(sumfile=False), "--yes", expect="checksum")
refused("wrong checksum: refused", Env(sumtext="0" * 64 + "  guarded-opencode-0.2.0.tar.gz\n"), "--yes", expect="does not match")
refused("checksum line for another file: refused", Env(sumtext="a" * 64 + "  other.tar.gz\n"), "--yes", expect="exactly one SHA-256 line")
refused("two checksum lines: refused", Env(sumtext=("a" * 64 + "  guarded-opencode-0.2.0.tar.gz\n") * 2), "--yes", expect="exactly one SHA-256 line")
refused("checksum that is not 64 hex digits: refused", Env(sumtext="abc  guarded-opencode-0.2.0.tar.gz\n"), "--yes", expect="exactly one SHA-256 line")
refused("not an archive at all (its checksum matches): refused", Env(archive=b"hello"), "--yes", expect="not a valid archive")
refused("an archive with a symbolic link: refused", Env(archive=bad("guarded-opencode-0.2.0/evil", tarfile.SYMTYPE, "/etc/passwd")), "--yes", expect="not a plain file")
refused("an archive with a hard link: refused", Env(archive=bad("guarded-opencode-0.2.0/evil", tarfile.LNKTYPE, "guarded")), "--yes", expect="not a plain file")
refused("an archive with a device: refused", Env(archive=bad("guarded-opencode-0.2.0/dev", tarfile.CHRTYPE, None)), "--yes", expect="not a plain file")
refused("a path with ..: refused", Env(archive=bad("guarded-opencode-0.2.0/../escape", tarfile.REGTYPE, None)), "--yes", expect="unsafe")
refused("an absolute path: refused", Env(archive=bad("/tmp/escape", tarfile.REGTYPE, None)), "--yes", expect="outside")
refused("a top folder with the wrong name: refused", Env(archive=tarball("0.2.0", top="guarded-opencode-0.1.0")), "--yes", expect="outside")
refused("a file name with a line break: refused", Env(archive=bad("guarded-opencode-0.2.0/a\nnew      fake", tarfile.REGTYPE, None)), "--yes", expect="unsafe")
refused("a file name with an escape code: refused", Env(archive=bad("guarded-opencode-0.2.0/a\x1b[2J", tarfile.REGTYPE, None)), "--yes", expect="unsafe")
refused("VERSION inside the archive does not match the tag: refused", Env(archive=tarball("0.2.0", files={"VERSION": b"9.9.9\n"})), "--yes", expect="inconsistent")
refused("an archive missing a required file: refused", Env(archive=tarball("0.2.0", drop=("bin/render.py",))), "--yes", expect="missing bin/render.py")
refused("more than 1000 entries: refused", Env(archive=tarball("0.2.0", files={f"f{i}": b"" for i in range(1001)})), "--yes", expect="too many")

# --- the network and the folder ---
with Env() as e:
    e.latest_url = "https://github.com/djhighmass/guarded-opencode/releases"
    code, out = e.run("--check"); check("no release published yet: a plain message, exit 1", code == 1 and "no release" in out, out)
with Env() as e:
    e.latest_url = "https://example.com/elsewhere"
    code, out = e.run("--check"); check("the releases page leads somewhere unexpected: exit 1", code == 1 and "unexpected address" in out, out)
with Env() as e:
    e.latest_url = TAG_PAGE + "v0.2.0-evil"
    code, out = e.run("--check"); check("a tag that is not vX.Y.Z: exit 1", code == 1 and "unexpected address" in out, out)
with Env(have="banana") as e:
    code, out = e.run("--yes"); check("an installed VERSION that is not X.Y.Z: refused", code == 1 and "not a plain release number" in out and not e.requests(), out)
with Env() as e:
    (e.root / "VERSION").unlink(); code, out = e.run("--yes"); check("a missing VERSION file: any release counts as newer, so it installs", code == 0 and e.read("VERSION") == "0.2.0\n", out)
with Env() as e:
    code, out = e.run("--nonsense"); check("an unknown option: exit 2", code == 2 and "unknown option" in out, out)
with Env() as e:
    (e.root / ".git").mkdir(); code, out = e.run("--yes")
    check("a git clone is left alone: told to use git, nothing downloaded", code == 0 and "pull" in out and not e.requests() and e.untouched(), out)

if os.geteuid() != 0:      # root ignores folder permissions
    with Env() as e:
        parent = e.root.parent; parent.chmod(0o555)
        try: code, out = e.run("--yes"); ok = code == 1 and "cannot create a folder next to" in out and e.untouched()
        finally: parent.chmod(0o755)
        check("a folder we cannot write next to: refused before anything is downloaded", ok and not e.downloaded_archive(), out)

with Env() as e:
    (e.root / "config/loop").symlink_to("/etc")
    code, out = e.run("--yes")
    check("a link inside the old folder is moved with it, never written through", code == 0 and e.read("VERSION") == "0.2.0\n" and next((e.root / ".update-backup").iterdir()).joinpath("config/loop").is_symlink(), out)

# --- 0.3.0 no longer ships the 0.1.x placeholder; 0.2.x updaters never needed it (the REQUIRED list above is the same in 0.2.0) ---
check("bin/update.py is gone", not (REPO / "bin/update.py").exists())
check("nothing requires bin/update.py", "update.py" not in (REPO / "bin/update.sh").read_text() and "update.py" not in (REPO / "guarded").read_text())

print(f"\n{len(failures)} failed" if failures else "\nall passed")
sys.exit(1 if failures else 0)
