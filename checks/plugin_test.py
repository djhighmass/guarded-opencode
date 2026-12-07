#!/usr/bin/env python3
"""Tests for `guarded plugin`: plugin.py parses its own arguments, and the launcher only passes them on. Needs no network.
Run:  python3 -I checks/plugin_test.py"""
import contextlib, importlib.util, io, os, pathlib, shutil, subprocess, sys, tempfile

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
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            a = plugin.parse_args(list(argv))
        except SystemExit:
            return None
    return a.name, a.check, a.yes


for argv, want in ((("context-mode",), ("context-mode", False, False)), (("context-mode", "--check"), ("context-mode", True, False)),
                   (("context-mode", "check"), ("context-mode", True, False)), (("context-mode", "--yes"), ("context-mode", False, True)),
                   (("context-mode", "check", "--yes"), ("context-mode", True, True)), (("--check", "context-mode"), ("context-mode", True, False)),
                   (("sandbox-mode", "--check"), ("sandbox-mode", True, False))):
    check(f"accepted: {' '.join(argv)}", parsed(*argv) == want, parsed(*argv))
for argv, why in (((), "no plugin name"), (("context-mode", "yes"), "a bare yes would skip the question"), (("context-mode", "--table", "/evil.tsv"), "the pinned table cannot be replaced"),
                  (("context-mode", "--dest", "/x"), "the install folder cannot be changed"), (("context-mode", "--ta", "/evil.tsv"), "no abbreviations"),
                  (("context-mode", "--ch"), "no abbreviations"), (("context-mode", "--bogus"), "unknown option"), (("check", "context-mode"), "the name comes first")):
    check(f"refused: {' '.join(argv) or '(nothing)'}  ({why})", parsed(*argv) is None)

# main(): it must not run without the folder the launcher provides, and it reads the table that ships next to it (never one given on the command line)
os.environ.pop("GUARDED_PLUGIN_DEST", None)
try:
    plugin.main(["context-mode", "--check"]); msg = "it ran"
except SystemExit as e:
    msg = str(e.code)
check("main refuses to run without GUARDED_PLUGIN_DEST", "guarded plugin" in msg, msg)
os.environ["GUARDED_PLUGIN_DEST"] = tempfile.mkdtemp()
try:
    plugin.main(["no-such-plugin", "--check"]); msg = "it ran"
except SystemExit as e:
    msg = str(e.code)
check("an unknown plugin name is named, with the shipped table", "'no-such-plugin' is not in" in msg and msg.endswith("config/plugins.tsv"), msg)
shutil.rmtree(os.environ.pop("GUARDED_PLUGIN_DEST"), ignore_errors=True)

# the launcher: a copy of it with a stand-in plugin.py shows exactly what it passes on
root = pathlib.Path(tempfile.mkdtemp()).resolve()
(root / "bin").mkdir(); (root / "home").mkdir()
shutil.copy(HERE / "guarded", root / "guarded")
(root / "bin" / "plugin.py").write_text("import os, sys\nprint('DEST', os.environ.get('GUARDED_PLUGIN_DEST'))\nfor a in sys.argv[1:]: print('ARG', a)\n")


def through_launcher(*words):
    env = {"PATH": os.environ["PATH"], "HOME": str(root / "home"), "GUARDED_STATE": str(root / "state")}
    r = subprocess.run([str(root / "guarded"), "plugin", *words], cwd=root / "home", env=env, capture_output=True, text=True, timeout=60)
    out = (r.stdout + r.stderr).splitlines()
    return r.returncode, [l[4:] for l in out if l.startswith("ARG ")], [l[5:] for l in out if l.startswith("DEST ")]


for words in (("context-mode", "check", "--yes"), ("--check", "context-mode"), ("context-mode", "--table", "/evil.tsv"), ("context-mode",), ()):
    code, got, dest = through_launcher(*words)
    check(f"launcher passes {' '.join(words) or '(nothing)'} on unchanged, with the plugins folder set", code == 0 and got == list(words) and dest == [str(root / "state" / "plugins")], (code, got, dest))
shutil.rmtree(root, ignore_errors=True)

print("\nPASS: all plugin tests passed." if not failed else "\nFAIL: " + ", ".join(failed))
sys.exit(1 if failed else 0)
