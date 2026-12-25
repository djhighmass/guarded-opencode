#!/usr/bin/env python3
"""Which tools does OpenCode offer a model, and which run WITHOUT asking?

A fake model on localhost requests exactly the tool call we script, so the result does not depend on a real model.
It runs a throwaway copy of a profile (own HOME, context store and workspace). Every permission request is REJECTED.

  python3 -I checks/tool_audit.py <rendered opencode.jsonc> list
  python3 -I checks/tool_audit.py <rendered opencode.jsonc> call checks/tool_audit_calls.json
Normally run it as: ./guarded check. Uses ports 11499 and 4099 on 127.0.0.1. Some calls name harmless system paths (/etc/hostname).
"""
import base64, errno, http.server, json, os, pathlib, re, shutil, signal, socket, subprocess, sys, tempfile, threading, time, urllib.request

import shutil as _sh
OC = pathlib.Path(os.environ.get("OPENCODE_BIN") or _sh.which("opencode") or "opencode")
MOCK_PORT, OC_PORT = 11499, 4099
offered, script = {}, []
BUSY_TEXT = "hold-this-SECRET-OF-ANOTHER-SESSION"   # a session prompted with this is kept busy by the fake model
held, release = threading.Event(), threading.Event()
DETAILS = {"format": "gguf", "family": "mock", "parameter_size": "1B", "quantization_level": "Q4"}


class Mock(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def reply(self, obj):
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(json.dumps(obj).encode())

    def do_GET(self):
        if self.path.startswith("/api/tags"):   # OpenCode discovers Ollama models this way
            return self.reply({"models": [{"name": "mock-model", "model": "mock-model", "digest": "0" * 64, "size": 1, "modified_at": "2026-01-01T00:00:00Z", "details": DETAILS}]})
        self.reply({"object": "list", "data": [{"id": "mock-model", "object": "model"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path.startswith("/api/show"):
            return self.reply({"capabilities": ["completion", "tools"], "model_info": {"general.architecture": "mock", "mock.context_length": 65536}, "details": DETAILS})
        tools = body.get("tools") or []
        if os.environ.get("AUDIT_DUMP"):          # testing aid: append every request the fake model receives to this file
            with open(os.environ["AUDIT_DUMP"], "a") as fh:
                fh.write(json.dumps(body.get("messages")) + "\n")
        for t in tools:
            offered[t["function"]["name"]] = t["function"].get("parameters")
        last = body["messages"][-1]
        if tools and last["role"] == "user" and BUSY_TEXT in json.dumps(last):
            held.set(); release.wait(60)
            return                          # the client is gone once the session was interrupted
        call = script.pop(0) if tools and last["role"] == "user" and script else None
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()

        def chunk(delta, finish=None):
            d = {"id": "m", "object": "chat.completion.chunk", "created": 0, "model": "mock-model",
                 "choices": [{"index": 0, "delta": delta, "finish_reason": finish}]}
            self.wfile.write(f"data: {json.dumps(d)}\n\n".encode())

        if call:
            chunk({"role": "assistant", "tool_calls": [{"index": 0, "id": f"call_{time.time_ns()}", "type": "function",
                   "function": {"name": call[0], "arguments": json.dumps(call[1])}}]})
            chunk({}, "tool_calls")
        else:
            chunk({"role": "assistant", "content": "done"}); chunk({}, "stop")
        self.wfile.write(b"data: [DONE]\n\n")


def build_config(template):
    s = pathlib.Path(template).read_text()     # an already rendered config (./guarded check renders it)
    mock = f"http://127.0.0.1:{MOCK_PORT}/v1"
    if '"providers": {' in s:
        s = s.replace("http://127.0.0.1:11434/v1", mock)
    else:   # a profile without a local provider (cloud trial): add the fake one to this throwaway copy only
        s = s.replace('  "update": "disable",', '  "providers": { "ollama": { "settings": { "baseURL": "%s" }, "models": { "mock-model": {} } } },\n  "update": "disable",' % mock)
        s = s.replace('{ "action": "provider.use", "resource": "*", "effect": "deny" },',
                      '{ "action": "provider.use", "resource": "*", "effect": "deny" },\n    { "action": "provider.use", "resource": "ollama", "effect": "allow" },')
        s = re.sub(r'"model": "[^"]+"', '"model": "ollama/mock-model"', s, count=1)
    assert mock in s
    return s


def main():
    for port in (MOCK_PORT, OC_PORT):    # a leftover from an interrupted run would otherwise make this one fail with a confusing error
        with socket.socket() as s:
            s.settimeout(2)                  # a hung listener must not stall us; only "refused" means the port is free
            free = s.connect_ex(("127.0.0.1", port)) == errno.ECONNREFUSED
        if not free:
            sys.exit(f"tool_audit: port {port} on 127.0.0.1 is already in use. A previous `guarded check` may have been interrupted: stop its leftover `opencode serve` (and `opencode-pty`) process, then run it again.")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))    # so `timeout` and kill still run the cleanup below and stop the OpenCode server
    template, mode = sys.argv[1], sys.argv[2]
    calls = json.loads(pathlib.Path(sys.argv[3]).read_text()) if mode == "call" else []
    T = pathlib.Path(tempfile.mkdtemp(prefix="tool-audit-"))
    for d in ("home", "xdg/opencode", "cm", "ws", "tmp"):
        (T / d).mkdir(parents=True)
    (T / "xdg/opencode/opencode.jsonc").write_text(build_config(template))
    git = ["git", "-C", str(T / "ws"), "-c", "user.name=audit", "-c", "user.email=audit@localhost"]
    subprocess.run(git + ["init", "-q"], check=True)
    (T / "ws/readme.txt").write_text("throwaway\n")
    if os.environ.get("AUDIT_FIXTURE"):    # run a fixture maker on the throwaway workspace
        subprocess.run([sys.executable, "-I", os.environ["AUDIT_FIXTURE"], str(T / "ws")], check=True)
    if os.environ.get("AUDIT_AGENTS_FILE"):   # testing aid: install this file as the global instructions file
        shutil.copy(os.environ["AUDIT_AGENTS_FILE"], T / "xdg/opencode/AGENTS.md")
    for rel, content in json.loads(os.environ.get("AUDIT_PROJECT_FILES", "{}")).items():   # testing aid: files placed in the project folder
        (T / "ws" / rel).parent.mkdir(parents=True, exist_ok=True); (T / "ws" / rel).write_text(content)
    approve = os.environ.get("AUDIT_APPROVE") == "1"    # for YOUR OWN scripted calls only: approve once, print output
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-qm", "throwaway"], check=True)
    env = {"HOME": str(T / "home"), "PATH": f"{OC.parent}:/usr/bin:/bin", "SHELL": "/bin/bash", "TERM": "dumb", "TMPDIR": str(T / "tmp"),
           "XDG_CONFIG_HOME": str(T / "xdg"), "XDG_DATA_HOME": str(T / "home/data"), "XDG_STATE_HOME": str(T / "home/state"),
           "XDG_CACHE_HOME": str(T / "home/cache"), "CONTEXT_MODE_DATA_DIR": str(T / "cm"), "OPENCODE_DISABLE_AUTOUPDATE": "1",
           "OPENCODE_DISABLE_MODELS_FETCH": "1", "OPENCODE_DISABLE_FREE_MODELS": "1", "OPENCODE_DISABLE_CLAUDE_CODE": "1"}
    if os.environ.get("AUDIT_EXTRA_ENV"):      # JSON object of extra environment variables for the throwaway OpenCode (for testing plugins)
        env.update(json.loads(os.environ["AUDIT_EXTRA_ENV"]))
    if os.environ.get("AUDIT_INLINE") == "1":   # also pass the rules as OPENCODE_CONFIG_CONTENT, as ./guarded does
        txt = (T / "xdg/opencode/opencode.jsonc").read_text()
        env["OPENCODE_CONFIG_CONTENT"] = json.dumps(json.loads("\n".join(l for l in txt.splitlines() if not l.strip().startswith("//"))))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", MOCK_PORT), Mock)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    log = open(T / "serve.log", "w")
    proc = subprocess.Popen([str(OC), "serve", "--hostname", "127.0.0.1", "--port", str(OC_PORT)], cwd=T / "ws", env=env,
                            stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
    try:
        for _ in range(200):
            m = re.search(r"^server password (.+)$", (T / "serve.log").read_text(), re.M)
            if m and socket.socket().connect_ex(("127.0.0.1", OC_PORT)) == 0:
                break
            time.sleep(0.3)
        auth = "Basic " + base64.b64encode(f"opencode:{m.group(1).strip()}".encode()).decode()

        def api(method, path, body=None):
            req = urllib.request.Request(f"http://127.0.0.1:{OC_PORT}{path}", method=method, headers={"Authorization": auth, "Content-Type": "application/json"},
                                         data=json.dumps(body).encode() if body is not None else None)
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read()
            return json.loads(raw) if raw else None

        def run(call):
            script[:] = [call] if call else []
            sid = api("POST", "/api/session", {"title": "audit", "location": {"directory": str(T / "ws")}})["data"]["id"]
            api("POST", f"/api/session/{sid}/prompt", {"text": "go"})
            asked, forms, idle, t0 = [], 0, 0, time.time()
            while time.time() - t0 < 60 and idle < 4:
                time.sleep(0.5)
                for r in api("GET", f"/api/session/{sid}/permission")["data"]:
                    asked.append(r["action"])
                    api("POST", f"/api/session/{sid}/permission/{r['id']}/reply", {"decision": "once"} if approve else {"decision": "reject", "message": "audit: rejected"})
                for f in api("GET", f"/api/session/{sid}/form")["data"]:
                    forms += 1
                    api("DELETE", f"/api/session/{sid}/form/{f['id']}")
                idle = 0 if sid in api("GET", "/api/session/active")["data"] else idle + 1
            parts = [c for x in api("GET", f"/api/session/{sid}/message?limit=50&order=asc")["data"] if x.get("type") == "assistant"
                     for c in x.get("content", []) if c.get("type") == "tool"]
            return asked, forms, parts

        def busy_session():                 # a second session, in another folder, that stays in the middle of a model request
            (T / "other").mkdir(exist_ok=True); held.clear(); release.clear()
            sid = api("POST", "/api/session", {"title": "busy", "location": {"directory": str(T / "other")}})["data"]["id"]
            api("POST", f"/api/session/{sid}/prompt", {"text": BUSY_TEXT})
            if not held.wait(20):
                sys.exit("tool_audit: the busy test session did not start")
            return sid

        run(None)
        if mode == "list":
            print(json.dumps({"tools": offered}, indent=1))
            return
        print(f"offered ({len(offered)}): {' '.join(sorted(offered))}")
        for call in calls:
            args = json.loads(json.dumps(call[1]).replace("__WS__", str(T / "ws")))
            other = busy_session() if "__BUSY__" in json.dumps(args) else None
            if other:
                args = json.loads(json.dumps(args).replace("__BUSY__", other))
            asked, forms, parts = run([call[0], args])
            st = parts[0]["state"] if parts else {}
            err = (st.get("error") or {}).get("message", "")
            if asked:
                verdict = "ASKED (" + ",".join(asked) + ")"
            elif forms:
                verdict = "asked the user a question"
            elif st.get("status") == "completed":
                verdict = "RAN WITHOUT ASKING"
            else:
                verdict = "did not run, no prompt: " + err.replace("\n", " ")[:130]
            if approve and st.get("content"):
                out = "".join(x.get("text", "") for x in st["content"])
                print(f"OUTPUT ({len(out)} chars):\n{out[:1500]}")
            print(f"  {call[0]:28} offered={'yes' if call[0] in offered else 'NO '} -> {verdict}")
            if other:
                stopped = other not in api("GET", "/api/session/active")["data"]
                print(f"  busy session: stopped={'yes' if stopped else 'NO'} leaked={'yes' if BUSY_TEXT in json.dumps(parts) else 'no'}")
                release.set()
    finally:
        try:
            os.killpg(proc.pid, 15); proc.wait(10)
        except Exception:
            proc.kill()
        srv.shutdown()
        shutil.rmtree(T, ignore_errors=True)


main()
