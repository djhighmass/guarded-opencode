#!/usr/bin/env python3
"""Tests for `guarded plugin`: plugin.py parses its own arguments, and the launcher only passes them on. Needs no network.
Run:  python3 -I checks/plugin_test.py"""
import base64, contextlib, hashlib, importlib.util, io, json, os, pathlib, shutil, subprocess, sys, tarfile, tempfile
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("plugin", HERE / "bin" / "plugin.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)          # only defines functions: nothing runs
failed = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"   {detail}"))
    if not ok:
        failed.append(name)


def parsed(*argv):
    """(name, check, yes) if plugin.py accepts these words, or None if it refuses them."""
    with contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
        try:
            a = plugin.parse_args(list(argv))
        except SystemExit:
            return None
    return a.name, a.check, a.yes


for argv, want in ((("context-mode",), ("context-mode", False, False)), (("context-mode", "--check"), ("context-mode", True, False)),
                   (("context-mode", "check"), ("context-mode", True, False)), (("context-mode", "--yes"), ("context-mode", False, True)),
                   (("context-mode", "check", "--yes"), ("context-mode", True, True)), (("context-mode", "--yes", "check"), ("context-mode", True, True)), (("--check", "context-mode"), ("context-mode", True, False)),
                   (("sandbox-mode", "--check"), ("sandbox-mode", True, False))):
    check(f"accepted: {' '.join(argv)}", parsed(*argv) == want, parsed(*argv))
for argv, why in (((), "no plugin name"), (("context-mode", "yes"), "a bare yes would skip the question"), (("context-mode", "--table", "/evil.tsv"), "the pinned table cannot be replaced"),
                  (("context-mode", "--dest", "/x"), "the install folder cannot be changed"), (("context-mode", "--ta", "/evil.tsv"), "no abbreviations"),
                  (("context-mode", "--ch"), "no abbreviations"), (("context-mode", "--bogus"), "unknown option"), (("check", "context-mode"), "the name comes first")):
    check(f"refused: {' '.join(argv) or '(nothing)'}  ({why})", parsed(*argv) is None)

# main(): it must not run without the folder the launcher provides, and it reads the table that ships next to it (never one given on the command line)
def main_says(argv, dest):
    with mock.patch.dict(os.environ):
        os.environ.pop("GUARDED_PLUGIN_DEST", None)
        if dest:
            os.environ["GUARDED_PLUGIN_DEST"] = dest
        try:
            plugin.main(argv); return "it ran"
        except SystemExit as e:
            return str(e.code)
msg = main_says(["context-mode", "--check"], None)
check("main refuses to run without GUARDED_PLUGIN_DEST", "guarded plugin" in msg, msg)
msg = main_says(["no-such-plugin", "--check"], "/nonexistent")
check("an unknown plugin name is named, with the shipped table", "'no-such-plugin' is not in" in msg and msg.endswith("config/plugins.tsv"), msg)

# the Node warning is only a hint: check the plain cases (the call to `node --version` is stubbed, except for an empty PATH)
def warning_with(needs, node_says):
    run = mock.Mock(side_effect=OSError) if node_says is None else mock.Mock(return_value=mock.Mock(stdout=node_says + "\n"))
    with mock.patch.object(plugin.subprocess, "run", run):
        return plugin.node_warning(needs), run.called
for says, warns in ((None, True), ("v22.1.0", True), ("v24.14.9", True), ("v9.0.0", True), ("garbage", True), ("v24.15.0", False), ("v25.0.0", False)):    # v9 < v24: numbers, not text
    got, _ = warning_with("node>=24.15.0", says)
    check(f"Node warning: node says {says!r} -> {'warns' if warns else 'silent'}", bool(got) == warns, got)
got, probed = warning_with("bubblewrap (Linux) or macOS; git", "v1.0.0")
check("a plugin that does not need Node is never checked and gets no warning", got is None and not probed, (got, probed))
with mock.patch.dict(os.environ, {"PATH": ""}):
    got = plugin.node_warning("node>=24.15.0")
check("really no node on PATH: the warning says 'not found' (and nothing crashes)", got is not None and "not found" in got and "24.15.0" in got, got)

# the launcher: a copy of it with a stand-in plugin.py shows exactly what it passes on
root = pathlib.Path(tempfile.mkdtemp()).resolve()
(root / "bin").mkdir(); (root / "home").mkdir()
shutil.copy(HERE / "guarded", root / "guarded")
(root / "bin" / "plugin.py").write_text("import os, sys\nprint('DEST', os.environ.get('GUARDED_PLUGIN_DEST'))\nfor a in sys.argv[1:]: print('ARG', a)\n")


def through_launcher(*words):
    env = {"PATH": os.environ["PATH"], "HOME": str(root / "home"), "GUARDED_STATE": str(root / "state"), "GUARDED_PLUGIN_DEST": "/evil"}   # a value exported by the user must lose
    r = subprocess.run([str(root / "guarded"), "plugin", *words], cwd=root / "home", env=env, capture_output=True, text=True, timeout=60)
    out = (r.stdout + r.stderr).splitlines()
    return r.returncode, [l[4:] for l in out if l.startswith("ARG ")], [l[5:] for l in out if l.startswith("DEST ")]


for words in (("context-mode", "check", "--yes"), ("--check", "context-mode"), ("context-mode", "--table", "/evil.tsv"), ("context-mode",), (),
              ("context-mode", "--model", "x", "--all"), ("context-mode", "--", "check"), ("context-mode", "--sandbox", "--auto")):    # the launcher's own options are not its business here
    code, got, dest = through_launcher(*words)
    check(f"launcher passes {' '.join(words) or '(nothing)'} on unchanged, with the plugins folder set", code == 0 and got == list(words) and dest == [str(root / "state" / "plugins")], (code, got, dest))
shutil.rmtree(root, ignore_errors=True)
for argv, code_want in ((["-h"], 0), (["context-mode", "--table", "/x"], 2)):
    r = subprocess.run([sys.executable, "-I", str(HERE / "bin" / "plugin.py"), *argv], capture_output=True, text=True, timeout=60)
    check(f"the real plugin.py under python -I: {' '.join(argv)} exits {code_want}", r.returncode == code_want, (r.returncode, r.stderr[-150:]))

# --- what main() does with a pinned row: a copy of plugin.py next to its own config/plugins.tsv, `get` stubbed (no network)
last_out = ""

def run_row(row, argv, answers, preseed=None):
    """Run main() on a one-row table. `answers` maps a URL part to the bytes `get` returns for it; `preseed` maps a path under plugins/ to the text of an already installed file. Returns (exit message or None, {path under plugins/: mode}); folders end in "/"."""
    t = pathlib.Path(tempfile.mkdtemp()).resolve()
    (t / "bin").mkdir(); (t / "config").mkdir(); (t / "plugins").mkdir()
    shutil.copy(HERE / "bin" / "plugin.py", t / "bin" / "plugin.py")
    (t / "config" / "plugins.tsv").write_text("\t".join(row) + "\n")
    for rel, text in (preseed or {}).items():
        (t / "plugins" / rel).parent.mkdir(parents=True, exist_ok=True); (t / "plugins" / rel).write_text(text)
    sp = importlib.util.spec_from_file_location("plugin_copy", t / "bin" / "plugin.py")
    mod = importlib.util.module_from_spec(sp); sp.loader.exec_module(mod)
    mod.get = lambda url: next(v for k, v in answers.items() if k in url)
    global last_out
    out = io.StringIO()
    with mock.patch.dict(os.environ, {"GUARDED_PLUGIN_DEST": str(t / "plugins")}), contextlib.redirect_stdout(out):
        try:
            mod.main(argv); msg = None
        except SystemExit as e:
            msg = str(e.code)
        except Exception as e:      # a crash fails the suite, whatever the test then asserts
            check(f"no uncaught exception ({row[0]} {argv})", False, repr(e)); msg = f"crashed: {e!r}"
    last_out = out.getvalue()
    modes = {str(f.relative_to(t / "plugins")) + ("" if f.is_file() else "/"): f.stat().st_mode for f in (t / "plugins").rglob("*")}
    shutil.rmtree(t, ignore_errors=True)
    return msg, modes

GH = {"api.github.com": json.dumps({"license": {"spdx_id": "MIT"}}).encode()}
SHA = "5bb76f4f92ce24cc96aa25635181d13ebe0c85f6"
for pin, ok in ((SHA, True), ("5bb76f4", False), ("main", False), (SHA.upper(), False)):
    with mock.patch.object(shutil, "which", return_value="/usr/bin/git"):      # the pin check must not depend on git being installed here
        msg, _ = run_row(("p", pin, pin, "https://github.com/o/r.git", "MIT", "", "git"), ["p", "--check"], GH)
    check(f"git pin {pin[:12]!r}: {'accepted' if ok else 'refused before any network call'}", (msg is None or msg == "0") == ok and (ok or "40-character" in str(msg)), msg)

buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as t:
    info = tarfile.TarInfo("package/run.js"); info.mode = 0o4755; info.size = 2
    t.addfile(info, io.BytesIO(b"x\n"))
gz = buf.getvalue()
integrity = "sha512-" + base64.b64encode(hashlib.sha512(gz).digest()).decode()
meta = json.dumps({"dist": {"integrity": integrity}, "license": "MIT"}).encode()
msg, modes = run_row(("p", "1.0.0", integrity, "https://registry.npmjs.org/p/-/p-1.0.0.tgz", "MIT", ""), ["p", "--yes"], {"-/p-1.0.0.tgz": gz, "registry.npmjs.org/p/1.0.0": meta})
mode = modes.get("p/package/run.js", -1)
check("an npm plugin installs", msg is None and mode != -1, msg)
check("... and its files lose the setuid bit (Pythons without tarfile.data_filter keep the old behaviour)", not hasattr(tarfile, "data_filter") or not mode & 0o4000, oct(mode))

# An install goes through a staging folder, so a failure leaves the previous install untouched and nothing else behind.
OLD = {"p/package/index.js": "OLD"}
NPM_ROW = ("p", "1.0.0", integrity, "https://registry.npmjs.org/p/-/p-1.0.0.tgz", "MIT", "")
def npm_answers(archive):
    return {"-/p-1.0.0.tgz": archive, "registry.npmjs.org/p/1.0.0": meta}
def untouched(files):
    return sorted(files) == ["p/", "p/package/", "p/package/index.js"]

buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w:gz") as t:
    info = tarfile.TarInfo("package/evil"); info.type = tarfile.SYMTYPE; info.linkname = "/etc/passwd"
    t.addfile(info)
evil = buf.getvalue()
evil_int = "sha512-" + base64.b64encode(hashlib.sha512(evil).digest()).decode()
EVIL_ROW = ("p", "1.0.0", evil_int, NPM_ROW[3], "MIT", "")
EVIL_ANSWERS = {"-/p-1.0.0.tgz": evil, "registry.npmjs.org/p/1.0.0": json.dumps({"dist": {"integrity": evil_int}, "license": "MIT"}).encode()}
msg, files = run_row(EVIL_ROW, ["p", "--yes"], EVIL_ANSWERS, OLD)
check("npm: an unsafe archive is refused and the previous install is untouched", "unsafe archive member" in str(msg) and untouched(files), (msg, sorted(files)))

msg, files = run_row(NPM_ROW, ["p", "--yes"], npm_answers(gz), OLD)
check("npm: a good install replaces the previous one and leaves nothing behind", msg is None and sorted(files) == ["p/", "p/package/", "p/package/run.js"], (msg, sorted(files)))

msg, files = run_row(NPM_ROW, ["p", "--yes"], npm_answers(b"not the pinned archive"), OLD)
check("npm: a download that fails the SHA-512 check leaves the previous install untouched", "SHA-512" in str(msg) and untouched(files), (msg, sorted(files)))

real_replace, real_mkdir = os.replace, pathlib.Path.mkdir
def failing_replace(*names):
    """os.replace that fails when moving a folder with one of these names (the swap steps)."""
    def replace(src, dst, *a, **k):
        if pathlib.Path(src).name in names:
            raise OSError("disk full")
        return real_replace(src, dst, *a, **k)
    return replace
with mock.patch.object(os, "replace", failing_replace(".p.new")):
    msg, files = run_row(NPM_ROW, ["p", "--yes"], npm_answers(gz), OLD)
check("npm: a swap that fails half way puts the previous install back", "untouched" in str(msg) and untouched(files), (msg, sorted(files)))
with mock.patch.object(os, "replace", failing_replace(".p.new")):
    msg, files = run_row(NPM_ROW, ["p", "--yes"], npm_answers(gz), {".p.old/package/index.js": "OLD"})
check("npm: a retry after a crash between the renames restores the only copy first", untouched(files), (msg, sorted(files)))
with mock.patch.object(os, "replace", failing_replace(".p.new", ".p.old")):
    msg, files = run_row(NPM_ROW, ["p", "--yes"], npm_answers(gz), OLD)
check("npm: if the previous install cannot be put back, say where it is and do not claim it is untouched", "by hand" in str(msg) and "untouched" not in str(msg) and ".p.old/package/index.js" in files, (msg, sorted(files)))
with mock.patch.object(pathlib.Path, "mkdir", lambda self, *a, **k: (_ for _ in ()).throw(PermissionError("read-only")) if self.name == ".p.new" else real_mkdir(self, *a, **k)):
    msg, files = run_row(NPM_ROW, ["p", "--yes"], npm_answers(gz), OLD)
check("npm: a staging folder that cannot be created gives a plain message and leaves the previous install untouched", "cannot create" in str(msg) and untouched(files), (msg, sorted(files)))

msg, files = run_row(EVIL_ROW, ["p", "--yes"], EVIL_ANSWERS, {".p.old/package/index.js": "OLD"})
check("npm: an install that fails before the swap restores a backup left by a crash", untouched(files), (msg, sorted(files)))
with mock.patch.object(os, "replace", failing_replace(".p.old")):
    msg, files = run_row(NPM_ROW, ["p", "--yes"], npm_answers(gz), {".p.old/package/index.js": "OLD"})
check("npm: if that backup cannot be restored, say where it is and do not claim it is untouched", "by hand" in str(msg) and "untouched" not in str(msg) and ".p.old/package/index.js" in files, (msg, sorted(files)))
msg, files = run_row(NPM_ROW, ["p", "--yes"], npm_answers(gz), {**OLD, ".p.old/stale.txt": "x"})
check("npm: a stale backup next to a live install is cleared by the next install", msg is None and sorted(files) == ["p/", "p/package/", "p/package/run.js"], (msg, sorted(files)))
real_rmtree = shutil.rmtree
def stuck_backup(path, *a, **k):
    if pathlib.Path(path).name == ".p.old":
        raise OSError("busy")
    return real_rmtree(path, *a, **k)
with mock.patch.object(shutil, "rmtree", stuck_backup):
    msg, files = run_row(NPM_ROW, ["p", "--yes"], npm_answers(gz), OLD)
check("npm: a backup that cannot be removed after a good install is reported, not ignored", msg is None and "p/package/run.js" in files and ".p.old" in last_out and "by hand" in last_out, (msg, last_out))

def fake_git(head, fail=False):
    """Stands in for git: clone makes a folder with a .git inside; rev-parse says `head`."""
    def run(cmd, **kw):
        args = cmd[3:]
        if fail and args[0] == "clone":
            raise subprocess.CalledProcessError(128, cmd, stderr="network is down")
        if args[0] == "clone":
            d = pathlib.Path(args[-1]); (d / ".git").mkdir(parents=True); (d / "new.txt").write_text("NEW")
        return subprocess.CompletedProcess(cmd, 0, stdout=head + "\n" if "rev-parse" in args else "")
    return run

GIT_ROW = ("p", SHA, SHA, "https://github.com/o/r.git", "MIT", "", "git")
GIT_OLD = {"p/index.js": "OLD"}
def git_untouched(files):
    return sorted(files) == ["p/", "p/index.js"]
def git_install(head, fail=False):
    with mock.patch.object(shutil, "which", return_value="/usr/bin/git"), mock.patch.object(subprocess, "run", fake_git(head, fail)):
        return run_row(GIT_ROW, ["p", "--yes"], GH, GIT_OLD)

msg, files = git_install("0" * 40, fail=True)
check("git: a failed clone gives a plain message and leaves the previous install untouched", "plugin:" in str(msg) and "untouched" in str(msg) and git_untouched(files), (msg, sorted(files)))
msg, files = git_install("0" * 40)
check("git: a checkout that is not the pinned commit is refused and the previous install is untouched", "does not match" in str(msg) and git_untouched(files), (msg, sorted(files)))
with mock.patch.object(os, "replace", failing_replace(".p.new")):
    msg, files = git_install(SHA)
check("git: a filesystem error while publishing gives a plain message and leaves the previous install untouched", "untouched" in str(msg) and git_untouched(files), (msg, sorted(files)))
msg, files = git_install(SHA)
check("git: a good install replaces the previous one, drops .git and records the commit", msg in (None, "0") and sorted(files) == ["p/", "p/.guarded-pinned-commit", "p/new.txt"], (msg, sorted(files)))

print("\nPASS: all plugin tests passed." if not failed else "\nFAIL: " + ", ".join(failed))
sys.exit(1 if failed else 0)
