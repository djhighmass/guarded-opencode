#!/usr/bin/env python3
"""Tests for `guarded plugin`: plugin.py parses its own arguments, and the launcher only passes them on. Needs no network.
Run:  python3 -I checks/plugin_test.py"""
import contextlib, importlib.util, io, os, pathlib, shutil, subprocess, sys, tempfile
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

print("\nPASS: all plugin tests passed." if not failed else "\nFAIL: " + ", ".join(failed))
sys.exit(1 if failed else 0)
