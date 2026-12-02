#!/usr/bin/env python3
"""Render config/base.jsonc into an OpenCode config.

usage: render.py --base FILE --out FILE --model PROVIDER/MODEL
                 [--allow-provider ID ...] [--no-web] [--allow-file FILE] [--plugin PATH ...] [--deny-tool NAME ...]
                 [--local-ctx N] [--local-max-output N]
A model "ollama/<tag>" also gets a localhost-only Ollama provider block.
"""
import argparse, json, pathlib, re, sys

p = argparse.ArgumentParser()
p.add_argument("--base", required=True); p.add_argument("--out", required=True); p.add_argument("--model", required=True)
p.add_argument("--allow-provider", action="append", default=[]); p.add_argument("--no-web", action="store_true"); p.add_argument("--allow-file")
p.add_argument("--plugin", action="append", default=[]); p.add_argument("--plugin-json", action="append", default=[]); p.add_argument("--deny-tool", action="append", default=[])
p.add_argument("--inline-out"); p.add_argument("--local-ctx", type=int, default=65536); p.add_argument("--local-max-output", type=int, default=8192)
a = p.parse_args()

if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.:+-]+", a.model):
    sys.exit(f"render: model must look like provider/model, got {a.model!r}")
provider = a.model.split("/", 1)[0]
allowed = list(dict.fromkeys([provider] + a.allow_provider))
for x in allowed:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", x):
        sys.exit(f"render: bad provider id {x!r}")

s = pathlib.Path(a.base).read_text()
tag = a.model.split("/", 1)[1]
providers_block = ""
if provider == "ollama":
    providers_block = f'''  "providers": {{
    "ollama": {{
      "settings": {{
        "baseURL": "http://127.0.0.1:11434/v1",
        // CPU prompt processing can exceed OpenCode's 5 minute default.
        "headerTimeout": 3600000,
        "chunkTimeout": 3600000
      }},
      "models": {{
        // OpenCode otherwise assumes the model's maximum context, not what Ollama allocates.
        {json.dumps(tag)}: {{ "limit": {{ "context": {a.local_ctx}, "output": {a.local_max_output} }} }}
      }}
    }}
  }},'''
sub = {
    "__MODEL__": a.model,
    "__PLUGINS__": json.dumps(a.plugin + [json.loads(x) for x in a.plugin_json]),
}
allow_rules = []
if a.allow_file and pathlib.Path(a.allow_file).is_file():
    for raw in pathlib.Path(a.allow_file).read_text().splitlines():
        pat = raw.strip()
        if not pat or pat.startswith("#"):
            continue
        if "\"" in pat or "\\" in pat:
            sys.exit(f"render: allow rule may not contain quotes or backslashes: {pat!r}")
        allow_rules.append(f'    {{ "action": "shell", "resource": "{pat}", "effect": "allow" }},')
web = not a.no_web
for t in a.deny_tool:
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", t):
        sys.exit(f"render: bad tool name {t!r}")
deny_perm = "\n".join(f'    {{ "action": "{t}", "resource": "*", "effect": "deny" }},' for t in a.deny_tool)
deny_pol = "\n".join(f'    {{ "action": "tool.use", "resource": "{t}:*", "effect": "deny" }},' for t in a.deny_tool)
lines_sub = {
    "__EXTRA_DENY_PERMISSIONS__": deny_perm,
    "__EXTRA_DENY_POLICIES__": deny_pol,
    "__USER_ALLOW__": "\n".join(allow_rules),
    "__WEB_CONFIG__": '  "websearch": { "provider": "parallel" },' if web else "",
    "__WEB_ALLOW__": '    { "action": "websearch.use", "resource": "parallel", "effect": "allow" },' if web else "",
    "__PROVIDER_ALLOWS__": "\n".join(f'    {{ "action": "provider.use", "resource": "{x}", "effect": "allow" }},' for x in allowed),
    "__PROVIDERS_BLOCK__": providers_block,
}
out = []
for line in s.splitlines():
    if line.strip() in lines_sub:
        if lines_sub[line.strip()]:
            out.append(lines_sub[line.strip()])
        continue
    for k, v in sub.items():
        line = line.replace(k, v)
    out.append(line)
text = "\n".join(out) + "\n"
assert not re.search(r"__[A-Z_]+__", re.sub(r"(?m)^\s*//.*$", "", text)), "unfilled placeholder"
# validate: drop whole-line // comments, then parse as JSON
json.loads("\n".join(l for l in text.splitlines() if not l.strip().startswith("//")))
o = pathlib.Path(a.out); o.parent.mkdir(parents=True, exist_ok=True); o.write_text(text)
if a.inline_out:   # same rules as one line of JSON, to be passed in OPENCODE_CONFIG_CONTENT (which beats a project's own opencode.json)
    i = pathlib.Path(a.inline_out); i.parent.mkdir(parents=True, exist_ok=True)
    i.write_text(json.dumps(json.loads("\n".join(l for l in text.splitlines() if not l.strip().startswith("//")))))
print(f"rendered {o} (model {a.model}; providers allowed: {', '.join(allowed)}; web search {'asks each time' if web else 'off'}; your allow rules: {len(allow_rules)})")
