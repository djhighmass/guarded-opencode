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

print("\nPASS: all launcher tests passed." if not failed else "\nFAIL: " + ", ".join(failed))
sys.exit(1 if failed else 0)
