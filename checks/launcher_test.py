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


def start(setup):
    """Make a fake home with a project folder, let `setup(home, project)` add things, run `guarded` there. Returns (exit code, output)."""
    home = pathlib.Path(tempfile.mkdtemp()).resolve()
    project = home / "proj"
    project.mkdir()
    setup(home, project)
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPENCODE_BIN": "/bin/true", "GUARDED_STATE": str(home / "state")}
    r = subprocess.run([str(LAUNCHER)], cwd=project, env=env, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr


def refused(out):
    return "has its own OpenCode settings" in out


code, out = start(lambda h, p: (h / ".opencode" / "bin").mkdir(parents=True))
check("OpenCode's own install folder (~/.opencode/bin) is not a settings folder", not refused(out) and code == 0, out)
code, out = start(lambda h, p: ((h / ".opencode" / "bin").mkdir(parents=True), (h / ".opencode" / "bin" / "opencode").write_text("x")))
check("... even with the program inside", not refused(out) and code == 0, out)
code, out = start(lambda h, p: (h / ".opencode" / "plugin").mkdir(parents=True))
check("refused: ~/.opencode with a plugin folder", code != 0 and refused(out), out)
code, out = start(lambda h, p: ((h / ".opencode" / "bin").mkdir(parents=True), (h / ".opencode" / "opencode.json").write_text("{}")))
check("refused: ~/.opencode with bin AND a settings file", code != 0 and refused(out), out)
code, out = start(lambda h, p: (h / ".opencode").mkdir())
check("an empty .opencode folder is not flagged", not refused(out) and code == 0, out)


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

print("\nPASS: all launcher tests passed." if not failed else "\nFAIL: " + ", ".join(failed))
sys.exit(1 if failed else 0)
