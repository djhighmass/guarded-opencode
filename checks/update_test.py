#!/usr/bin/env python3
"""Tests for `guarded update` (bin/update.py). No network and no OpenCode needed: archives are built in memory and the download
functions are replaced. Run:  python3 -I checks/update_test.py   (prints PASS or FAIL lines; exit code 1 if anything failed)."""
import contextlib, importlib.util, io, pathlib, sys, tarfile, tempfile

HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("update", HERE.parent / "bin" / "update.py")
update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update)

REQ = {"guarded": b"#!/bin/sh\n", "bin/render.py": b"", "bin/update.py": b"", "config/base.jsonc": b"", "VERSION": b"0.2.0\n"}


def archive(files, top="guarded-opencode-0.2.0", extra=None):
    """A .tar.gz as GitHub builds it: one top folder. `extra` is a list of ready-made (TarInfo, bytes|None) entries."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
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
        return str(e.code)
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
    d = pathlib.Path(tempfile.mkdtemp())
    for name, data in {**REQ, "VERSION": version.encode() + b"\n", **extra}.items():
        (d / name).parent.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(data)
    (d / "guarded").chmod(0o755)
    return d


def run_main(root, files, version="0.2.0", args=("--yes",), tty=False, answer="y"):
    """Run update.main() with the release lookup and download replaced. Returns (stop message or None, calls to fetch)."""
    calls = []
    update.resolve_release = lambda: (version, "https://example.invalid/x.tar.gz")
    update.fetch = lambda url: (calls.append(url), archive(files))[1]
    if tty:
        class Tty:
            def isatty(self): return True
        update.sys.stdin, update.input = Tty(), lambda prompt: answer
    with contextlib.redirect_stdout(io.StringIO()):
        return dies(update.main, ["--root", str(root), *args]), calls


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
update.MAX_FILES = 3
check("refused: too many files", dies(update.read_tree, archive(REQ)) is not None)
update.MAX_FILES = 500

# --- downloads ---
try:
    update.fetch("http://example.com/x.tar.gz")
    check("refused: http:// address", False)
except ValueError:
    check("refused: http:// address", True)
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

# --- refusing ---
root = installed()
msg, _ = run_main(root, {**REQ, "VERSION": b"0.1.9\n"})
check("refused: VERSION does not match the release tag", msg is not None and "inconsistent" in msg and (root / "VERSION").read_text() == "0.1.0\n", msg)
msg, _ = run_main(root, {k: v for k, v in REQ.items() if k != "config/base.jsonc"})
check("refused: archive missing a required file", msg is not None and "does not look like" in msg, msg)
msg, _ = run_main(root, new, args=("--check",))
check("--check changes nothing", msg is None and (root / "VERSION").read_text() == "0.1.0\n")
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
check("refused: a link that leaves the folder, with nothing written", msg is not None and (root / "docs/GUARDS.md").read_bytes() == b"old\n" and not (outside / "target").exists(), msg)

# --- a git clone is left alone ---
root = installed()
(root / ".git").mkdir()
msg, calls = run_main(root, new)
check("a git clone is not touched", msg is None and calls == [] and (root / "VERSION").read_text() == "0.1.0\n")

print("\nFAIL: " + ", ".join(failures) if failures else "\nPASS: all update tests passed.")
sys.exit(1 if failures else 0)
