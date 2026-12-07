#!/usr/bin/env python3
"""Tests for the launcher's refusal to start in a folder with its own OpenCode settings. Needs no network and no OpenCode (a stand-in program is used).
Run:  python3 -I checks/launcher_test.py"""
import os, pathlib, subprocess, sys, tempfile

LAUNCHER = pathlib.Path(__file__).resolve().parent.parent / "guarded"
failed = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"   {detail}"))
    if not ok:
        failed.append(name)


def start(setup, nested=False):
    """Make a fake home with a project folder (home/proj, or home/work/proj when nested), let `setup(home, project)` add things, run `guarded` there.
    Returns (exit code, output)."""
    home = pathlib.Path(tempfile.mkdtemp()).resolve()
    project = home / "work" / "proj" if nested else home / "proj"
    project.mkdir(parents=True)
    setup(home, project)
    marker = home / "program-ran"
    program = home / "fake-opencode"        # stands in for OpenCode: records that the launcher really started it
    program.write_text(f'#!/bin/sh\ntouch "{marker}"\n')
    program.chmod(0o755)
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPENCODE_BIN": str(program), "GUARDED_STATE": str(home / "state")}
    r = subprocess.run([str(LAUNCHER)], cwd=project, env=env, capture_output=True, text=True, timeout=60)
    ran = marker.exists()
    if r.returncode == 0 and not ran and "has its own OpenCode settings" not in r.stdout + r.stderr:
        return 99, "the program never ran: " + r.stdout + r.stderr
    return r.returncode, r.stdout + r.stderr + ("\n[program ran]" if ran else "\n[program did not run]")


def refused(out):
    return "has its own OpenCode settings" in out and "[program did not run]" in out


def started(code, out):
    return code == 0 and "[program ran]" in out and "has its own OpenCode settings" not in out


code, out = start(lambda h, p: (h / ".opencode" / "bin").mkdir(parents=True))
check("OpenCode's own install folder (~/.opencode/bin) is not a settings folder", started(code, out), out)
code, out = start(lambda h, p: ((h / ".opencode" / "bin").mkdir(parents=True), (h / ".opencode" / "bin" / "opencode").write_text("x")))
check("... even with the program inside", started(code, out), out)
code, out = start(lambda h, p: (h / ".opencode" / "plugin").mkdir(parents=True))
check("refused: ~/.opencode with a plugin folder", code != 0 and refused(out), out)
code, out = start(lambda h, p: ((h / ".opencode" / "bin").mkdir(parents=True), (h / ".opencode" / "opencode.json").write_text("{}")))
check("refused: ~/.opencode with bin AND a settings file", code != 0 and refused(out), out)
code, out = start(lambda h, p: (h / ".opencode").mkdir())
check("an empty .opencode folder is not flagged", started(code, out), out)


def linked(h, p):
    elsewhere = h / "elsewhere"
    (elsewhere / "bin").mkdir(parents=True)
    (h / ".opencode").symlink_to(elsewhere)
code, out = start(linked)
check("refused: .opencode that is a link", code != 0 and refused(out), out)
code, out = start(lambda h, p: (p / "opencode.json").write_text("{}"))
check("refused: opencode.json in the project", code != 0 and refused(out), out)
code, out = start(lambda h, p: (p / ".opencode").mkdir() or (p / ".opencode" / "agent").mkdir())
check("refused: .opencode/agent in the project", code != 0 and refused(out), out)
code, out = start(lambda h, p: (p / ".opencode" / "bin").mkdir(parents=True))
check("refused: a PROJECT with .opencode/bin (the exemption is for your home folder only)", code != 0 and refused(out), out)


def parent_with_bin(h, p):      # a .opencode/bin in a folder BETWEEN home and the project
    (h / "work" / ".opencode" / "bin").mkdir(parents=True)
code, out = start(parent_with_bin, nested=True)
check("refused: a parent folder (not home) with .opencode/bin", code != 0 and refused(out), out)
code, out = start(lambda h, p: (h / ".opencode" / "bin").mkdir(parents=True), nested=True)
check("not flagged: ~/.opencode/bin two folders above the project", started(code, out), out)


def bin_is_link(h, p):
    (h / "elsewhere").mkdir()
    (h / ".opencode").mkdir()
    (h / ".opencode" / "bin").symlink_to(h / "elsewhere")
code, out = start(bin_is_link)
check("refused: ~/.opencode/bin that is a link", code != 0 and refused(out), out)
code, out = start(lambda h, p: (h / ".opencode").write_text("x"))
check("refused: .opencode that is a plain file", code != 0 and refused(out), out)
code, out = start(lambda h, p: ((h / ".opencode" / "bin").mkdir(parents=True), (h / ".opencode" / ".DS_Store").write_text("x")))
check("refused: ~/.opencode with a stray file next to bin (documented)", code != 0 and refused(out), out)
if os.geteuid() != 0:
    def unreadable(h, p):
        (h / ".opencode" / "plugin").mkdir(parents=True)
        (h / ".opencode").chmod(0)
    code, out = start(unreadable)
    check("refused (fails closed): an unreadable ~/.opencode", code != 0 and refused(out), out)

# --- `guarded plugin NAME ...`: the launcher must hand the plugin script only the words it should. A stand-in plugin.py records what it was given. ---
import re, shutil
def plugin_args(*args):
    """Run a copy of the launcher with a stand-in bin/plugin.py. Returns (exit code, the words plugin.py received after the name (a list), or the launcher's message (a string))."""
    root = pathlib.Path(tempfile.mkdtemp()).resolve()
    (root / "bin").mkdir()
    shutil.copy(LAUNCHER, root / "guarded")
    (root / "bin" / "plugin.py").write_text("import sys\nprint('GOT')\nfor a in sys.argv[1:]: print('ARG', a)\n")   # one word per line, so spaces cannot confuse the test
    home = root / "home"; home.mkdir()
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "GUARDED_STATE": str(home / "state")}
    r = subprocess.run([str(root / "guarded"), "plugin", *args], cwd=home, env=env, capture_output=True, text=True, timeout=60)
    out = r.stdout + r.stderr
    if "GOT" not in out.splitlines():
        return r.returncode, out
    words = [l[4:] for l in out.splitlines() if l.startswith("ARG ")]
    return r.returncode, words[words.index("context-mode") + 1:] if "context-mode" in words else words
for label, args, want in (("--check", ("context-mode", "--check"), ["--check"]),
                          ("the word check without dashes", ("context-mode", "check"), ["--check"]),
                          ("an en dash from copy and paste", ("context-mode", "\u2013check"), ["--check"]),
                          ("an em dash from copy and paste", ("context-mode", "\u2014check"), ["--check"]),
                          ("--yes", ("context-mode", "--yes"), ["--yes"]),
                          ("both options", ("context-mode", "check", "--yes"), ["--check", "--yes"]),
                          ("no option at all", ("context-mode",), [])):
    code, got = plugin_args(*args)
    check(f"plugin: {label} reaches plugin.py as {want}", code == 0 and got == want, (code, got))
for label, args in (("the bare word yes (it would skip the question)", ("context-mode", "yes")), ("a typed --table", ("context-mode", "--table", "/evil.tsv")),
                    ("a typed --dest", ("context-mode", "--dest", "/x")), ("an abbreviation of --table", ("context-mode", "--ta", "/evil.tsv")),
                    ("an unknown option", ("context-mode", "--bogus"))):
    code, got = plugin_args(*args)
    check(f"plugin: refused before plugin.py runs: {label}", code != 0 and isinstance(got, str) and "unknown option" in got, (code, got))
for label, args in (("the option first", ("--check", "context-mode")), ("check first", ("check", "context-mode")), ("an en dash first", ("\u2013check", "context-mode")), ("a -- in the way (the option ends up first)", ("context-mode", "--", "--check"))):
    code, got = plugin_args(*args)
    check(f"plugin: {label} gives the 'name first' message", code != 0 and isinstance(got, str) and "plugin name first" in got, (code, got))
code, got = plugin_args()
check("plugin: no name gives the usage line and does not run plugin.py", code != 0 and isinstance(got, str) and "usage: guarded plugin" in got, (code, got))

# plugin.py itself (defence in depth): an abbreviation such as --ta must not be accepted as --table. argparse fails before anything is read or downloaded.
r = subprocess.run([sys.executable, "-I", str(LAUNCHER.parent / "bin" / "plugin.py"), "--table", "/nonexistent/real.tsv", "--dest", "/nonexistent/real", "context-mode", "--ta", "/evil.tsv"],
                   capture_output=True, text=True, timeout=60)
check("plugin.py rejects an abbreviated option (--ta) instead of treating it as --table", r.returncode == 2 and "unrecognized arguments" in r.stderr, (r.returncode, r.stderr[-200:]))

# --- node version check inside bin/plugin.py (the function is cut out of the script and run on its own) ---
src = (LAUNCHER.parent / "bin" / "plugin.py").read_text()
m = re.search(r"^def node_too_old.*?(?=^node_problem)", src, re.S | re.M)
ns = {"re": re}
exec(m.group(0), ns)
too_old = ns["node_too_old"]
for have, want, expect in (("not found", ">=24.15.0", True), ("v24.14.9", ">=24.15.0", True), ("v24.15.0", ">=24.15.0", False), ("v24.23.0", ">=24.15.0", False),
                           ("v25.0.0", ">=24.15.0", False), ("v9.99.0", ">=24.15.0", True), ("v24.23.0", None, False), ("v24.23.0", ">=18 || >=20", False), ("garbage", ">=24.15.0", False), ("not found", None, False),
                           ("v24.14.0-rc.1", ">=24.15.0", True), ("v24.15.0-rc.1", ">=24.15.0", False), ("v24.23.0+build", ">=24.15.0", False), ("v23.9.9", ">=24", True), ("v24.0.0", ">=24", False),
                           ("v24.14.0", ">=24.15", True), ("v24.15.0", ">=24.15", False), ("", ">=24.15.0", False), ("v24.0.0", ">=24.15.0 <26", False), ("v20.0.0", "^24.15.0", False)):
    check(f"node check: have {have!r}, needs {want!r} -> too old is {expect}", too_old(have, want) is expect, too_old(have, want))

print("\nPASS: all launcher tests passed." if not failed else "\nFAIL: " + ", ".join(failed))
sys.exit(1 if failed else 0)
