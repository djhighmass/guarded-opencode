#!/usr/bin/env python3
"""Pick an earlier OpenCode session of this folder. Used by `guarded resume`.

Reads `opencode session list --format json` on stdin, shows a numbered list (newest first) on the terminal, and prints the chosen session id on stdout.
Enter = the newest, a number = that one, q = quit (prints nothing). It needs a terminal: it asks on /dev/tty, not on stdin.
Only ids of the form ses_<letters and digits> are accepted, and titles are cleaned of control characters, so nothing in a session can reach the terminal or the command line.
"""
import json, re, sys

MAX_TITLE = 70


def parse_sessions(text):
    """The sessions in `text` that are safe to show, newest first: [{"id", "title", "updated"}]."""
    try:
        data = json.loads(text)
    except ValueError:
        return []
    out = []
    for s in data if isinstance(data, list) else []:
        if not isinstance(s, dict) or not re.fullmatch(r"ses_[A-Za-z0-9]+", str(s.get("id", ""))):
            continue
        title = "".join(c if c.isprintable() else " " for c in str(s.get("title") or ""))
        updated = s.get("updated")
        out.append({"id": s["id"], "title": " ".join(title.split())[:MAX_TITLE], "updated": updated if isinstance(updated, (int, float)) else 0})
    return sorted(out, key=lambda s: s["updated"], reverse=True)


def menu(sessions):
    import time
    return "\n".join(f"  {i}) {s['title'] or '(no title)'}   {time.strftime('%Y-%m-%d %H:%M', time.localtime(s['updated'] / 1000)) if s['updated'] else ''}".rstrip()
                     for i, s in enumerate(sessions, 1))


def choose(sessions, reply):
    """The id for `reply`, None for q; ValueError for anything else."""
    reply = reply.strip()
    if reply == "":
        return sessions[0]["id"]
    if reply.lower() == "q":
        return None
    if re.fullmatch(r"[0-9]+", reply) and 1 <= int(reply) <= len(sessions):
        return sessions[int(reply) - 1]["id"]
    raise ValueError(reply)


def main():
    sessions = parse_sessions(sys.stdin.read())
    if not sessions:
        sys.exit("guarded: no earlier sessions in this folder.")
    try:
        tin, tout = open("/dev/tty", "r"), open("/dev/tty", "w")      # two files: a terminal cannot be opened "r+" in text mode
    except OSError:
        sys.exit("guarded: resume needs a terminal to ask which session you want.")
    with tin, tout:
        print(f"Sessions in this folder, newest first:\n{menu(sessions)}", file=tout)
        while True:
            print(f"Resume which one? [1-{len(sessions)}, Enter = 1, q = quit] ", end="", file=tout, flush=True)
            reply = tin.readline()
            if not reply:        # the terminal closed
                sys.exit(1)
            try:
                chosen = choose(sessions, reply)
            except ValueError:
                print("Please type a number from the list, Enter or q.", file=tout)
                continue
            break
    if chosen:
        print(chosen)


if __name__ == "__main__":
    main()
