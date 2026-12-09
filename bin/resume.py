#!/usr/bin/env python3
"""Pick an earlier OpenCode session of this folder. Used by `guarded resume`.

Usage: resume.py FOLDER. Reads `opencode session list --format json` on stdin, keeps only the sessions of FOLDER (OpenCode lists the whole project, but the launcher's project-settings check covers only the folder you are in and its parents), shows a numbered list (newest first) on the terminal, and prints the chosen session id on stdout.
Enter = the newest, a number = that one, q = quit (prints nothing). It needs a terminal: it asks on /dev/tty, not on stdin.
Only ids of the form ses_<letters and digits> are accepted, and titles are cleaned of control characters, so nothing in a session can reach the terminal or the command line.
"""
import json, os, re, sys, time

MAX_TITLE = 70


def parse_sessions(text):
    """The sessions in `text` that are safe to show, newest first: [{"id", "title", "directory", "updated"}]; "directory" is only for matching, never shown. ValueError if `text` is not a JSON list (OpenCode failed, or changed its output)."""
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError("not a list")
    out = []
    for s in data:
        if not isinstance(s, dict) or not re.fullmatch(r"ses_[A-Za-z0-9]+", str(s.get("id", ""))):
            continue
        clean = lambda v: " ".join("".join(c if c.isprintable() else " " for c in str(v or "")).split())
        title, directory = clean(s.get("title")), s.get("directory")
        updated = s.get("updated")
        out.append({"id": s["id"], "title": title[:MAX_TITLE], "directory": directory if isinstance(directory, str) else "", "updated": updated if type(updated) in (int, float) and 0 < updated < 1e14 else 0})
    return sorted(out, key=lambda s: s["updated"], reverse=True)


def here(sessions, folder):
    """The sessions that belong to `folder` itself (symlinks resolved)."""
    def same(path):
        try:
            return os.path.isabs(path) and os.path.realpath(path) == os.path.realpath(folder)
        except ValueError:        # not a usable path
            return False
    return [s for s in sessions if same(s["directory"])]


def menu(sessions):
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
    try:
        listed = parse_sessions(sys.stdin.read())
    except ValueError:
        sys.exit("guarded: could not read the session list from OpenCode.")
    sessions = here(listed, sys.argv[1])
    if not sessions:
        others = f" ({len(listed)} in other folders of this project: cd there and run guarded resume)" if listed else ""
        sys.exit(f"guarded: no earlier sessions in this folder{others}.")
    try:
        tin, tout = open("/dev/tty", "r"), open("/dev/tty", "w")      # two files: a terminal cannot be opened "r+" in text mode
    except OSError:
        sys.exit("guarded: resume needs a terminal to ask which session you want.")
    with tin, tout:
        print(f"Sessions in this folder, newest first:\n{menu(sessions)}", file=tout)
        while True:
            print(f"Resume which one? [1-{len(sessions)}, Enter = 1, q = quit] ", end="", file=tout, flush=True)
            try:
                reply = tin.readline()
            except KeyboardInterrupt:
                reply = ""
            if not reply:        # Ctrl-D, Ctrl-C or the terminal closed
                sys.exit("\nguarded: cancelled.")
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
