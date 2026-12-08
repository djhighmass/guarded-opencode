#!/usr/bin/env python3
"""Tests for `guarded resume` (bin/resume.py and its launcher wiring). Needs no network and no OpenCode (a stand-in program is used).
Run:  python3 -I checks/resume_test.py"""
import importlib.util, json, os, pathlib, pty, select, subprocess, sys, tempfile, time

ROOT = pathlib.Path(__file__).resolve().parent.parent
LAUNCHER = ROOT / "guarded"
failed = []


def check(name, ok, detail=""):
    print(("PASS  " if ok else "FAIL  ") + name + ("" if ok else f"   {detail}"))
    if not ok:
        failed.append(name)


spec = importlib.util.spec_from_file_location("resume", ROOT / "bin" / "resume.py")
resume = importlib.util.module_from_spec(spec)
spec.loader.exec_module(resume)

# what `opencode session list --format json` really prints (OpenCode 2.4.x): id, title, updated and created in milliseconds, projectId, directory
def row(i, title, updated):
    return {"id": f"ses_{i}", "title": title, "updated": updated, "created": updated - 5, "projectId": "p", "directory": "/x"}

OLD, MID, NEW = row("aaa", "old one", 1_000_000), row("bbb", "middle", 2_000_000), row("ccc", "newest", 3_000_000)

# --- parse_sessions: newest first, only what is safe to show and to pass on
got = resume.parse_sessions(json.dumps([OLD, NEW, MID]))
check("sessions come newest first", [s["id"] for s in got] == ["ses_ccc", "ses_bbb", "ses_aaa"], got)
check("empty list, garbage and the wrong JSON type all mean 'no sessions'",
      all(resume.parse_sessions(t) == [] for t in ("[]", "", "not json", "{}", "null", '"x"')))
bad = [{"id": "x; rm -rf ~", "title": "t", "updated": 1}, {"id": "--fork", "title": "t", "updated": 1}, {"id": "ses_ok", "updated": 1}, "str", 5, {"title": "no id"}]
got = resume.parse_sessions(json.dumps(bad + [NEW]))
check("ids that are not ses_<letters/digits> are dropped, a missing title is allowed", [s["id"] for s in got] == ["ses_ok", "ses_ccc"] or [s["id"] for s in got] == ["ses_ccc", "ses_ok"], got)
nasty = row("zzz", "\x1b[2Jhello\x07\nworld\t" + "x" * 300, 5)
t = resume.parse_sessions(json.dumps([nasty]))[0]["title"]
check("titles lose escape and control characters, are one line and are cut short", all(c.isprintable() for c in t) and "\x1b" not in t and len(t) <= 80 and t.startswith("[2Jhello"), repr(t))
check("a title that is not text does not crash it", resume.parse_sessions(json.dumps([{"id": "ses_q", "title": 5, "updated": "soon"}]))[0]["id"] == "ses_q")

# --- choose: Enter = newest, number = that one, q = quit, anything else is refused
S = resume.parse_sessions(json.dumps([OLD, MID, NEW]))
check("Enter picks the newest", resume.choose(S, "") == "ses_ccc")
check("1 is the newest, 3 the oldest", resume.choose(S, "1") == "ses_ccc" and resume.choose(S, " 3 ") == "ses_aaa")
check("q and Q quit (None)", resume.choose(S, "q") is None and resume.choose(S, "Q") is None)
for reply in ("0", "4", "-1", "abc", "1 2", "1;ls", "--fork", "ses_aaa"):
    try:
        resume.choose(S, reply); ok = False
    except ValueError:
        ok = True
    check(f"refused: {reply!r}", ok)

# --- the menu shows a number, the title and no raw ids needed
m = resume.menu(S)
check("the menu has one numbered line per session, newest first", m.splitlines()[0].lstrip().startswith("1") and "newest" in m.splitlines()[0] and len(m.splitlines()) == 3, m)


# --- the launcher: `guarded resume` with a stand-in OpenCode
def setup(sessions):
    home = pathlib.Path(tempfile.mkdtemp()).resolve()
    (home / "proj").mkdir()
    (home / "list.json").write_text(sessions if isinstance(sessions, str) else json.dumps(sessions))
    fake = home / "fake-opencode"        # `--version`, `session list` print what we set up; any other call is recorded
    fake.write_text('#!/bin/sh\n'
                    'case "$1 $2" in\n'
                    '  "--version "*) echo "opencode v2.4.2" ;;\n'
                    f'  "session list") cat "{home}/list.json" ;;\n'
                    f'  *) echo "$@" >> "{home}/calls" ;;\n'
                    'esac\n')
    fake.chmod(0o755)
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "OPENCODE_BIN": str(fake), "GUARDED_STATE": str(home / "state")}
    return home, env


def calls(home):
    f = home / "calls"
    return f.read_text().splitlines() if f.exists() else []


def run_no_terminal(sessions):
    home, env = setup(sessions)
    r = subprocess.run([str(LAUNCHER), "resume"], cwd=home / "proj", env=env, capture_output=True, text=True, timeout=60, start_new_session=True, stdin=subprocess.DEVNULL)
    return home, r


def run_on_terminal(sessions, typed):
    """Run `guarded resume` with a real (pseudo) terminal and type `typed` at the prompt."""
    home, env = setup(sessions)
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(home / "proj")
        os.execve(str(LAUNCHER), [str(LAUNCHER), "resume"], env)
    out, sent, deadline = b"", False, time.time() + 60
    while time.time() < deadline:
        if select.select([fd], [], [], 0.2)[0]:
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
            if not sent and b"?" in out.split(b"\n")[-1] + out[-200:]:
                os.write(fd, typed.encode() + b"\n"); sent = True
    _, status = os.waitpid(pid, 0)
    return home, os.waitstatus_to_exitcode(status), out.decode(errors="replace")


home, r = run_no_terminal([NEW])
check("no terminal: it says so, exits non-zero and starts nothing", r.returncode != 0 and "terminal" in r.stderr + r.stdout and calls(home) == [], (r.returncode, r.stderr[-200:], calls(home)))
home, r = run_no_terminal([])
check("no sessions: a plain message, exit non-zero, nothing started", r.returncode != 0 and "no earlier sessions" in (r.stderr + r.stdout).lower() and calls(home) == [], (r.returncode, r.stderr[-200:]))
home, code, out = run_on_terminal([OLD, MID, NEW], "")
check("Enter resumes the newest session in OpenCode", code == 0 and any("--session ses_ccc" in c for c in calls(home)), (code, calls(home), out[-300:]))
home, code, out = run_on_terminal([OLD, MID, NEW], "3")
check("3 resumes the third (oldest) session", code == 0 and any("--session ses_aaa" in c for c in calls(home)), (code, calls(home), out[-300:]))
check("... and it starts through the normal guarded start (standalone)", any(c.startswith("--standalone") for c in calls(home)), calls(home))
home, code, out = run_on_terminal([OLD, MID, NEW], "q")
check("q quits and starts nothing", code == 0 and calls(home) == [], (code, calls(home), out[-300:]))
home, code, out = run_on_terminal([nasty], "1")
check("the escape sequence in a title never reaches the terminal", "\x1b[2J" not in out, repr(out[-300:]))

if failed:
    print(f"\nFAILED: {len(failed)}"); sys.exit(1)
print("\nPASS: all resume tests passed.")
