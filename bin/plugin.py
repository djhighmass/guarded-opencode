#!/usr/bin/env python3
"""Install or check a pinned OpenCode plugin from the npm registry.

usage: plugin.py --table config/plugins.tsv --dest DIR NAME [--check] [--yes]
  --check  only read registry metadata and compare it with the pinned values; downloads nothing
  default  show what will be downloaded and ask; --yes skips the question
The tarball is verified against the pinned SHA-512 (and the registry's) before anything is extracted.
Nothing is run. Nothing is installed outside DIR.
"""
import argparse, base64, hashlib, io, json, os, pathlib, re, shutil, subprocess, sys, tarfile, urllib.request

p = argparse.ArgumentParser(allow_abbrev=False)
p.add_argument("--table", required=True); p.add_argument("--dest", required=True); p.add_argument("name")
p.add_argument("--check", action="store_true"); p.add_argument("--yes", action="store_true")
a = p.parse_args()

row = None
for line in pathlib.Path(a.table).read_text().splitlines():
    f = line.split("\t")
    if line and not line.startswith("#") and f[0] == a.name:
        row = f
if not row:
    sys.exit(f"plugin: '{a.name}' is not in {a.table}")
name, version, integrity, tarball, lic, needs = row[:6]
kind = row[6] if len(row) > 6 else "npm"
if kind == "npm" and not re.fullmatch(r"https://registry\.npmjs\.org/[A-Za-z0-9@._/-]+\.tgz", tarball):
    sys.exit("plugin: tarball URL must be on registry.npmjs.org")
if kind == "git" and not re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.git", tarball):
    sys.exit("plugin: git source must be an https://github.com/<owner>/<repo>.git URL")


def install_git():
    if not shutil.which("git"):
        sys.exit("plugin: git is required to install this plugin")
    owner_repo = tarball[len("https://github.com/"):-len(".git")]
    meta = json.loads(get(f"https://api.github.com/repos/{owner_repo}"))
    reg_lic = (meta.get("license") or {}).get("spdx_id")
    print(f"{name} @ {version[:12]}  source: {tarball}  licence: {reg_lic} (pinned: {lic})  needs: {needs}")
    if reg_lic != lic:
        sys.exit("plugin: the repository licence differs from the pinned licence; read it before installing")
    try:
        get(f"https://api.github.com/repos/{owner_repo}/commits/{version}")
        print("pinned commit exists in the repository: YES")
    except Exception:
        sys.exit("plugin: the pinned commit was not found in the repository. Nothing installed.")
    if a.check:
        print("check only: nothing downloaded."); sys.exit(0)
    print(f"\nWill clone {tarball}, check out exactly commit {version}, verify it, and place it in {a.dest}/{name}. Nothing is built or run; the .git folder is removed afterwards.")
    if not a.yes and input("Continue? [y/N] ").strip().lower() != "y":
        sys.exit("cancelled")
    dest = pathlib.Path(a.dest) / name
    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    def git(*args):
        return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], env=env, capture_output=True, text=True, check=True).stdout.strip()
    git("clone", "--quiet", tarball, str(dest))
    git("-C", str(dest), "-c", "advice.detachedHead=false", "checkout", "--quiet", version)
    head = git("-C", str(dest), "rev-parse", "HEAD")
    if head != version:
        shutil.rmtree(dest); sys.exit(f"plugin: checked-out commit {head} does not match the pinned {version}. Removed.")
    (dest / ".guarded-pinned-commit").write_text(head + "\n")
    shutil.rmtree(dest / ".git")
    print(f"verified commit {head[:12]} and placed it in {dest}. ./guarded --sandbox will load it (settings: config/sandbox.json).")
    sys.exit(0)

def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "guarded-opencode"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()

if kind == "git":
    install_git()   # exits when done
meta = json.loads(get(f"https://registry.npmjs.org/{name}/{version}"))
reg_int, reg_lic, reg_node = meta["dist"].get("integrity"), meta.get("license"), (meta.get("engines") or {}).get("node")
node = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip() if shutil.which("node") else "not found"
print(f"{name}@{version}  licence: {reg_lic} (pinned: {lic})  needs node {reg_node}  your node: {node}")


def node_too_old(have, want):
    """True if `have` ("v24.23.0", "v24.14.0-rc.1" or "not found") does not satisfy a ">=X", ">=X.Y" or ">=X.Y.Z" requirement.
    Any other requirement (ranges, ||, ^) or an unreadable version is NOT reported: we only warn when we are sure."""
    m_w = re.fullmatch(r">=\s*(\d+)(?:\.(\d+))?(?:\.(\d+))?", (want or "").strip())
    if not m_w:
        return False
    if have == "not found":
        return True
    m_h = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?", have)       # a prerelease or build suffix (-rc.1) is ignored
    return bool(m_h) and tuple(map(int, m_h.groups())) < tuple(int(x or 0) for x in m_w.groups())


node_problem = node_too_old(node, reg_node)
if node_problem:
    print(f"WARNING: this plugin needs node {reg_node}; " + ("Node was not found on this machine" if node == "not found" else f"yours is {node}") + ". It can still be installed, but it may not run until Node is installed or updated.")
print(f"registry integrity matches the pinned value: {'YES' if reg_int == integrity else 'NO  <-- do not install'}")
if reg_int != integrity:
    sys.exit(1)
if reg_lic != lic:
    sys.exit("plugin: the registry licence differs from the pinned licence; read it before installing")
if a.check:
    print("check only: nothing downloaded."); sys.exit(0)
print(f"\nWill download {tarball} (about {meta['dist'].get('unpackedSize', 0)//1_000_000} MB unpacked), verify it, and extract it to {a.dest}/{name}/package.")
print("It is source-available under its own licence; this tool does not copy or modify it. No sudo, nothing is run.")
if not a.yes and input("Continue? [y/N] ").strip().lower() != "y":
    sys.exit("cancelled")
data = get(tarball)
got = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
if got != integrity:
    sys.exit(f"plugin: downloaded file does not match the pinned SHA-512 (got {got[:30]}...). Nothing extracted.")
dest = pathlib.Path(a.dest) / name
if dest.exists():
    shutil.rmtree(dest)
dest.mkdir(parents=True)
with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
    for m in t.getmembers():
        target = (dest / m.name).resolve()
        if not str(target).startswith(str(dest.resolve()) + "/") or m.issym() or m.islnk() or m.isdev():
            sys.exit(f"plugin: refusing unsafe archive member {m.name!r}")
    t.extractall(dest)
print(f"verified and extracted to {dest}/package. ./guarded start will load it automatically (use --no-plugins to skip).")
