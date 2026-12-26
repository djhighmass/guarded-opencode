#!/usr/bin/env python3
"""Tests for the launcher: the refusal to start in a folder with its own OpenCode settings, and `resume`. Needs no network and no OpenCode (a stand-in program is used).
Run:  python3 -I checks/launcher_test.py"""
import os, pathlib, shutil, subprocess, sys, tempfile

LAUNCHER = pathlib.Path(__file__).resolve().parent.parent / "guarded"
failed = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"   {detail}"))
    if not ok:
        failed.append(name)


def tmp():
    """A fresh folder for a fake home. Not under a system folder (on macOS $TMPDIR is under /private/var), and /tmp may not exist (Termux)."""
    for base in ("/tmp", os.environ.get("TMPDIR"), os.path.expanduser("~")):
        if base and os.path.isdir(base) and os.access(base, os.W_OK) and not os.path.realpath(base).startswith(("/private/etc", "/private/var", "/var/")):
            return pathlib.Path(tempfile.mkdtemp(dir=base)).resolve()
    raise SystemExit("no writable folder outside the system folders for the test homes")


def start(setup, nested=False, args=(), via_link=False):
    """Make a fake home with a project folder (home/proj, or home/work/proj when nested), let `setup(home, project)` add things, run `guarded ARGS` there.
    Returns (exit code, output)."""
    home = tmp()
    project = home / "work" / "proj" if nested else home / "proj"
    project.mkdir(parents=True)
    setup(home, project)
    marker = home / "program-ran"
    program = home / "fake-opencode"        # stands in for OpenCode: records that the launcher really started it
    program.write_text(f'#!/bin/sh\ncase "$1" in --version) echo "opencode v2.4.5" ;; *) echo "$@" > "{marker}" ;; esac\n')
    program.chmod(0o755)
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPENCODE_BIN": str(program), "GUARDED_STATE": str(home / "state")}
    cwd = project
    if via_link:                            # a shell that `cd`s through a link keeps the link as PWD
        cwd = home / "link"
        cwd.symlink_to(project)
        env["PWD"] = str(cwd)
    r = subprocess.run([str(LAUNCHER), *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
    ran = marker.exists()
    if r.returncode == 0 and not ran and "has its own OpenCode settings" not in r.stdout + r.stderr:
        return 99, "the program never ran: " + r.stdout + r.stderr
    return r.returncode, r.stdout + r.stderr + (f"\n[program ran]\n[args: {marker.read_text().strip()}]" if ran else "\n[program did not run]")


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
code, out = start(lambda h, p: (p.parent / "opencode.json").write_text("{}"), nested=True, via_link=True)
check("refused: settings in a parent of the real folder, when started through a link", code != 0 and refused(out), out)
def run_in(cwd, home, args=(), exe=LAUNCHER):
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "GUARDED_STATE": str(cwd / "state")}
    r = subprocess.run([str(exe), *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=60)
    return r.returncode, r.stdout + r.stderr
def from_home_through_link():
    base = tmp()
    (base / "real").mkdir()
    (base / "link").symlink_to(base / "real")      # $HOME is a link to the real home folder
    return run_in(base / "real", base / "link")      # in the real home folder, with HOME set to the link
code, out = from_home_through_link()
check("refused: your home folder, even when $HOME is a link", code != 0 and "refusing to start in your home folder" in out, out)
code, out = run_in(tmp(), "/nonexistent-home", ("help",))
check("help still works when $HOME does not exist", code == 0 and "guarded resume" in out, out)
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


# --- `guarded resume`: starts OpenCode the usual way with /sessions typed in, so one Enter opens OpenCode's own session list
code, out = start(lambda h, p: None, args=("resume",))
check("resume starts OpenCode with /sessions typed in and nothing else", code == 0 and "[args: --standalone --prompt /sessions]" in out, out[-300:])
check("resume says what to press, warns that OpenCode remembers ctrl+a, and about a saved hosted model", all(w in out for w in ("press Enter", "remembers", "current directory", "hosted models receive everything", "keeps the model it used")), out[-500:])
code, out = start(lambda h, p: None, args=("resume", "--auto"))
check("resume --auto passes --auto on, like start", code == 0 and "[args: --standalone --auto --prompt /sessions]" in out, out[-300:])
code, out = start(lambda h, p: (p / ".opencode").mkdir(), args=("resume",))
check("resume in a folder with its own settings is refused like start", code != 0 and refused(out), out[-300:])
help_line = next(l for l in subprocess.run([str(LAUNCHER), "help"], capture_output=True, text=True, timeout=60).stdout.splitlines() if l.startswith("guarded resume"))
check("the help line for resume does not promise this folder only (OpenCode remembers ctrl+a)", "unless" in help_line, help_line)

# --- HOME unset (a bare `env -i`, some containers): help still works, anything else says what is wrong
nohome = lambda *a: subprocess.run([str(LAUNCHER), *a], env={"PATH": os.environ["PATH"]}, capture_output=True, text=True, timeout=60)
r = nohome("help")
check("help works with HOME unset", r.returncode == 0 and "guarded [options]" in r.stdout, r.stderr)
r = nohome("where")
check("other commands with HOME unset say so, not 'unbound variable'", r.returncode != 0 and "HOME is not set" in r.stderr and "unbound" not in r.stderr, r.stderr)

# --- install / uninstall: the link in ~/.local/bin, found even when `guarded` is run through another link
home = tmp(); link = home / ".local" / "bin" / "guarded"
(home / "via").symlink_to(LAUNCHER)
code, out = run_in(home, home, ("install",), exe=home / "via")
check("install links ~/.local/bin/guarded to the real launcher, even through another link", code == 0 and link.resolve() == LAUNCHER.resolve(), out)
code, out = run_in(home, home, ("install",), exe=link)
check("install again, through that link, is accepted", code == 0, out)
code, out = run_in(home, home, ("uninstall",))
check("uninstall removes the link", code == 0 and not link.is_symlink(), out)
link.write_text("not ours")
code, out = run_in(home, home, ("install",))
check("install refuses another file named guarded", code != 0 and "not this tool" in out and link.read_text() == "not ours", out)
link.unlink(); link.symlink_to("/bin/ls")
code, out = run_in(home, home, ("uninstall",))
check("uninstall leaves a link that points elsewhere", code == 0 and link.is_symlink(), out)

# --- `guarded check` failing: it must say a new OpenCode is the usual cause, and which OpenCode this is (a stand-in audit that reports a tool running without asking, and a stand-in OpenCode)
root = tmp()
shutil.copytree(LAUNCHER.parent / "config", root / "config"); (root / "bin").mkdir(); (root / "checks").mkdir()
for f in ("guarded", "bin/render.py"):
    shutil.copy(LAUNCHER.parent / f, root / f)
(root / "checks" / "tool_audit.py").write_text("print('  some_tool  RAN WITHOUT ASKING')\n")
(root / "checks" / "tool_audit_calls.json").write_text("[]")
oc = root / "fake-opencode"; oc.write_text('#!/bin/sh\necho "opencode v2.9.9"\n'); oc.chmod(0o755)
run_check = lambda: subprocess.run([str(root / "guarded"), "check"], cwd=root, env={"PATH": os.environ["PATH"], "HOME": str(root), "GUARDED_STATE": str(root / "state"), "OPENCODE_BIN": str(oc)}, capture_output=True, text=True, timeout=60)
r = run_check()
check("guarded check fails when a tool ran without asking, shows the OpenCode version and says a new version is the usual cause",
      r.returncode == 1 and "FAIL: these tools ran without asking: some_tool" in r.stdout and "v2.9.9" in r.stdout and "new OpenCode version" in r.stdout, r.stdout[-300:] + r.stderr[-200:])
oc.write_text("#!/bin/sh\n"); r = run_check()
check("... and says 'unknown' when OpenCode prints no version", r.returncode == 1 and "Your OpenCode is: unknown." in r.stdout, r.stdout[-300:])

# --- `guarded check` when the audit gives nothing to read: say so plainly, do not blame a new OpenCode version
(root / "checks" / "tool_audit.py").write_text("print('nothing useful')\n")
for f in ("hostile_project_files.json", "hostile_project_calls.json", "auto_calls.json"):
    shutil.copy(LAUNCHER.parent / "checks" / f, root / "checks" / f)
r = run_check()
check("guarded check: an audit with no readable results is reported as that, not as a version change",
      r.returncode == 1 and "FAIL" in r.stdout and "no readable results" in r.stdout and "new OpenCode version" not in r.stdout, r.stdout[-300:] + r.stderr[-200:])

(root / "checks" / "tool_audit.py").write_text("print('  execute  offered=yes -> did not run')\n")   # output cut short after a violation
r = run_check()
check("guarded check: a violation seen before the output was cut short is still reported as one",
      r.returncode == 1 and "auto-approve would let a denied tool run" in r.stdout and "no readable results" not in r.stdout, r.stdout[-300:] + r.stderr[-200:])

rows = ["  read  offered=yes -> ran"] + ["  shell  offered=yes -> did not run"] * 10       # no second read row: the outside-folder read was never checked
(root / "checks" / "tool_audit.py").write_text(f"print({chr(10).join(rows)!r})\n")
r = run_check()
check("guarded check: a missing outside-folder read row is reported as unreadable results, not as a denied tool running",
      r.returncode == 1 and "no readable results" in r.stdout and "denied tool run" not in r.stdout, r.stdout[-300:] + r.stderr[-200:])

(root / "checks" / "tool_audit.py").write_text("print('  busy session: stopped=yes leaked=yes')\n")
r = run_check()
check("guarded check fails when interrupting a busy session showed that session's content",
      r.returncode == 1 and "showed another session's content" in r.stdout, r.stdout[-300:] + r.stderr[-200:])

# --- `--sandbox` when bubblewrap cannot start (a stand-in bwrap that fails): the message must point to our README, which has the Ubuntu fix
if os.uname().sysname == "Linux":
    stub = root / "stub"; stub.mkdir(); (stub / "bwrap").write_text("#!/bin/sh\nexit 1\n"); (stub / "bwrap").chmod(0o755)
    r = subprocess.run([str(root / "guarded"), "--sandbox", "check"], cwd=stub, env={"PATH": f"{stub}:{os.environ['PATH']}", "HOME": str(root), "GUARDED_STATE": str(root / "state"), "OPENCODE_BIN": str(oc)}, capture_output=True, text=True, timeout=60)
    check("--sandbox refused because bubblewrap cannot start points to our README's AppArmor steps, which exist",
          r.returncode != 0 and "Ubuntu 24.04 AppArmor" in r.stderr and "### Ubuntu 24.04 AppArmor" in (LAUNCHER.parent / "README.md").read_text(), r.stderr[-300:])

# --- the audit when its port is already taken (a leftover `opencode serve` from an interrupted check): a plain message, no traceback
import socket
busy = socket.socket(); busy.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
try:
    busy.bind(("127.0.0.1", 4099)); busy.listen(0)
    fill = [socket.socket() for _ in range(3)]      # a full accept queue, as with a hung server: connecting to it blocks
    for c in fill:
        c.setblocking(False); c.connect_ex(("127.0.0.1", 4099))
except OSError:
    pass                                            # something else already holds the port: the audit must still refuse
dummy = root / "dummy.jsonc"; dummy.write_text("{}")
r = subprocess.run([sys.executable, "-I", str(LAUNCHER.parent / "checks" / "tool_audit.py"), str(dummy), "list"], env={"PATH": os.environ["PATH"], "OPENCODE_BIN": str(oc)}, capture_output=True, text=True, timeout=30)
busy.close()
check("tool_audit: port 4099 already in use gives a plain message naming a port, not a traceback",
      r.returncode != 0 and ("port 4099" in r.stderr or "port 11499" in r.stderr) and "already in use" in r.stderr and "Traceback" not in r.stderr, r.stderr[-300:])

print("\nPASS: all launcher tests passed." if not failed else "\nFAIL: " + ", ".join(failed))
sys.exit(1 if failed else 0)
