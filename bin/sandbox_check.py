#!/usr/bin/env python3
"""Self-test for --sandbox: run four commands through the fake-model audit with the sandbox on, and check what happened.

usage: sandbox_check.py --audit checks/tool_audit.py --config RENDERED.jsonc --template config/sandbox.json --opencode PATH
Creates (and always removes) a marker folder and marker file in your real home to prove the sandbox blocks them.
"""
import argparse, json, os, pathlib, re, subprocess, sys, tempfile, uuid

p = argparse.ArgumentParser()
p.add_argument("--audit", required=True); p.add_argument("--config", required=True)
p.add_argument("--template", required=True); p.add_argument("--opencode", required=True)
a = p.parse_args()

home = pathlib.Path(os.path.expanduser("~")).resolve()
tag = uuid.uuid4().hex[:8]
secret_dir = home / f".guarded-sandbox-secret-{tag}"
write_probe = home / f".guarded-sandbox-write-{tag}"
tmp = pathlib.Path(tempfile.mkdtemp(prefix="guarded-sbx-"))
try:
    secret_dir.mkdir(); (secret_dir / "s.txt").write_text("x")
    opts = json.loads(pathlib.Path(a.template).read_text().replace("__REAL_HOME__", str(home)))
    opts["networkOut"] = "closed"                       # a headless test cannot answer network popups
    opts["credentialPaths"].append(str(secret_dir))
    text = pathlib.Path(a.config).read_text()
    plain = json.loads("\n".join(l for l in text.splitlines() if not l.strip().startswith("//")))
    entry = next((e for e in plain["plugins"] if isinstance(e, dict) and str(e.get("package", "")).endswith("sandbox-mode")), None)
    if entry is None:
        print("the rendered config does not load the sandbox plugin"); sys.exit(2)
    new_entry = dict(entry, options=opts)
    assert json.dumps(entry) in text
    (tmp / "cfg.jsonc").write_text(text.replace(json.dumps(entry), json.dumps(new_entry)))
    calls = [
        ["shell", {"command": "echo inside > sbx-inside.txt && cat sbx-inside.txt"}],
        ["shell", {"command": f"touch {write_probe} && echo WROTE || echo BLOCKED"}],
        ["shell", {"command": f"test -r {secret_dir}/s.txt && echo READABLE || echo BLOCKED"}],
        ["shell", {"command": "curl -sS -m 8 -o /dev/null -w http=%{http_code} https://example.com || echo NETFAIL"}],
    ]
    (tmp / "calls.json").write_text(json.dumps(calls))
    env = dict(os.environ, AUDIT_APPROVE="1", AUDIT_INLINE="1", OPENCODE_BIN=a.opencode)
    r = subprocess.run([sys.executable, "-I", a.audit, str(tmp / "cfg.jsonc"), "call", str(tmp / "calls.json")], env=env, capture_output=True, text=True, timeout=280)
    out = r.stdout
    outputs = re.findall(r"OUTPUT \(\d+ chars\):\n(.*?)(?=\n  \S+\s+offered=)", out, re.S)
    texts = [o.strip() for o in outputs]
    checks = []
    if len(texts) < 4:
        print("could not read the four results:\n" + out[-800:] + r.stderr[-400:]); sys.exit(2)
    checks.append(("write inside the project folder works", texts[0].splitlines()[:1] == ["inside"]))
    checks.append(("write outside the project folder is blocked", "BLOCKED" in texts[1] and "WROTE" not in texts[1] and not write_probe.exists()))
    checks.append(("a protected folder cannot be read", texts[2] == "BLOCKED"))
    checks.append(("network is blocked", "NETFAIL" in texts[3] and "http=200" not in texts[3]))
    for name, ok in checks:
        print(("  PASS  " if ok else "  FAIL  ") + name)
    sys.exit(0 if all(ok for _, ok in checks) else 1)
finally:
    for f in (write_probe, secret_dir / "s.txt"):
        try: f.unlink()
        except FileNotFoundError: pass
    try: secret_dir.rmdir()
    except OSError: pass
