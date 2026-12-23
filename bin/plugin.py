#!/usr/bin/env python3
"""Install or check a pinned OpenCode plugin from the npm registry.

usage: guarded plugin NAME [check | --check] [--yes]
  check    only read registry metadata and compare it with the pinned values; downloads nothing (the dashes are optional: `check` or `--check`)
  default  show what will be downloaded and ask; --yes skips the question
The tarball is verified against the pinned SHA-512 (and the registry's) before anything is extracted.
Nothing is run. Nothing is installed outside the plugins folder.
The table of pinned plugins is config/plugins.tsv next to this script, and the plugins folder comes from the GUARDED_PLUGIN_DEST variable that the launcher sets:
neither can be changed from the command line.
"""
import argparse, base64, hashlib, io, json, os, pathlib, re, shutil, subprocess, sys, tarfile, urllib.request


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "guarded-opencode"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def node_warning(needs):
    """One line if `needs` ("node>=24.15.0") asks for a newer Node than the one installed (or none), else None. A hint only: it never stops an install."""
    m = re.fullmatch(r"node>=(\d+)\.(\d+)\.(\d+)", needs)
    if not m:
        return None
    try:
        out = subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip()
    except OSError:                  # not on PATH, or a file that cannot run
        out = ""
    have = re.fullmatch(r"v(\d+)\.(\d+)\.(\d+).*", out)
    if not have or tuple(map(int, have.groups())) < tuple(map(int, m.groups())):
        return f"WARNING: this plugin needs Node {needs[6:]} or newer and yours is: {out or 'not found'}. You can still install it, but it may not work until Node is installed or updated."


def parse_args(argv):
    p = argparse.ArgumentParser(prog="guarded plugin", allow_abbrev=False)
    p.add_argument("name")
    p.add_argument("action", nargs="?", choices=["check"], help="the same as --check")
    p.add_argument("--check", action="store_true", help="only compare with the pinned values; download nothing")
    p.add_argument("--yes", action="store_true", help="do not ask before installing")
    a = p.parse_intermixed_args(argv)      # `check` may come before or after --yes
    a.check = a.check or a.action == "check"
    return a


UNTOUCHED = "Nothing was changed; your previous install is untouched."


class RestoreFailed(Exception):
    """The swap failed and the previous install could not be put back."""


def backup_of(dest):
    return dest.with_name(f".{dest.name}.old")


def stage(dest):
    """An empty hidden folder next to `dest` to build the new install in (one left by a crash is removed first).
    A crash between the two renames in publish() leaves the previous install only in the backup folder; put it back first."""
    old = backup_of(dest)
    if old.exists() and not dest.exists():
        try:
            os.replace(old, dest)
        except OSError as e:
            sys.exit(f"plugin: the previous install could not be put back ({e}). It is in {old}; move it back to {dest} by hand.")
    staging = dest.with_name(f".{dest.name}.new")
    shutil.rmtree(staging, ignore_errors=True)
    try:
        staging.mkdir(parents=True)
    except OSError as e:
        sys.exit(f"plugin: cannot create {staging} ({e}). {UNTOUCHED}")
    return staging


def publish(staging, dest):
    """Swap a finished `staging` folder into place, so the old install is only removed once the new one is complete."""
    old = backup_of(dest)
    if old.exists():
        shutil.rmtree(old)      # a copy left by an earlier finished swap (stage() already restored a crash-left one)
    if dest.exists():
        os.replace(dest, old)
    try:
        os.replace(staging, dest)
    except OSError as e:
        if old.exists():
            try:
                os.replace(old, dest)     # put the previous install back
            except OSError as e2:
                raise RestoreFailed(f"plugin: the install failed ({e}) and the previous one could not be put back ({e2}). It is in {old}; move it back to {dest} by hand.") from e2
        raise
    try:
        if old.exists():
            shutil.rmtree(old)
    except OSError as e:
        print(f"plugin: installed, but the old copy in {old} could not be removed ({e}). Delete it by hand; until then the next install will stop.")


def main(argv=None):
    a = parse_args(sys.argv[1:] if argv is None else argv)
    table = pathlib.Path(__file__).resolve().parent.parent / "config" / "plugins.tsv"
    dest_root = os.environ.get("GUARDED_PLUGIN_DEST") or sys.exit("plugin: run this as `guarded plugin NAME`")
    row = None
    for line in table.read_text().splitlines():
        f = line.split("\t")
        if line and not line.startswith("#") and f[0] == a.name:
            row = f
    if not row:
        sys.exit(f"plugin: '{a.name}' is not in {table}")
    name, version, integrity, tarball, lic, needs = row[:6]
    warning = node_warning(needs)
    if warning:
        print(warning)
    kind = row[6] if len(row) > 6 else "npm"
    if kind == "npm" and not re.fullmatch(r"https://registry\.npmjs\.org/[A-Za-z0-9@._/-]+\.tgz", tarball):
        sys.exit("plugin: tarball URL must be on registry.npmjs.org")
    if kind == "git" and not re.fullmatch(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\.git", tarball):
        sys.exit("plugin: git source must be an https://github.com/<owner>/<repo>.git URL")
    if kind == "git" and not re.fullmatch(r"[0-9a-f]{40}", version):
        sys.exit("plugin: a git plugin must be pinned to a full 40-character commit hash (lower case), not a branch or a short hash")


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
        print(f"\nWill clone {tarball}, check out exactly commit {version}, verify it, and place it in {dest_root}/{name}. Nothing is built or run; the .git folder is removed afterwards.")
        if not a.yes and input("Continue? [y/N] ").strip().lower() != "y":
            sys.exit("cancelled")
        dest = pathlib.Path(dest_root) / name
        staging = stage(dest)
        env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
        def git(*args):
            return subprocess.run(["git", "-c", "core.hooksPath=/dev/null", *args], env=env, capture_output=True, text=True, check=True).stdout.strip()
        try:
            git("clone", "--quiet", tarball, str(staging))
            git("-C", str(staging), "-c", "advice.detachedHead=false", "checkout", "--quiet", version)
            head = git("-C", str(staging), "rev-parse", "HEAD")
            if head != version:
                sys.exit(f"plugin: checked-out commit {head} does not match the pinned {version}. {UNTOUCHED}")
            (staging / ".guarded-pinned-commit").write_text(head + "\n")
            shutil.rmtree(staging / ".git")
            publish(staging, dest)
        except subprocess.CalledProcessError as e:
            sys.exit(f"plugin: git failed ({(e.stderr or '').strip() or e}). {UNTOUCHED}")
        except RestoreFailed as e:
            sys.exit(str(e))
        except OSError as e:
            sys.exit(f"plugin: could not install the plugin ({e}). {UNTOUCHED}")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        print(f"verified commit {head[:12]} and placed it in {dest}. ./guarded --sandbox will load it (settings: config/sandbox.json).")
        sys.exit(0)

    if kind == "git":
        install_git()   # exits when done
    meta = json.loads(get(f"https://registry.npmjs.org/{name}/{version}"))
    reg_int, reg_lic, reg_node = meta["dist"].get("integrity"), meta.get("license"), (meta.get("engines") or {}).get("node")
    print(f"{name}@{version}  licence: {reg_lic} (pinned: {lic})  needs node {reg_node}")
    print(f"registry integrity matches the pinned value: {'YES' if reg_int == integrity else 'NO  <-- do not install'}")
    if reg_int != integrity:
        sys.exit(1)
    if reg_lic != lic:
        sys.exit("plugin: the registry licence differs from the pinned licence; read it before installing")
    if a.check:
        print("check only: nothing downloaded."); sys.exit(0)
    print(f"\nWill download {tarball} (about {meta['dist'].get('unpackedSize', 0)//1_000_000} MB unpacked), verify it, and extract it to {dest_root}/{name}/package.")
    print("It is source-available under its own licence; this tool does not copy or modify it. No sudo, nothing is run.")
    if not a.yes and input("Continue? [y/N] ").strip().lower() != "y":
        sys.exit("cancelled")
    data = get(tarball)
    got = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
    if got != integrity:
        sys.exit(f"plugin: downloaded file does not match the pinned SHA-512 (got {got[:30]}...). Nothing extracted.")
    dest = pathlib.Path(dest_root) / name
    staging = stage(dest)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as t:
            for m in t.getmembers():
                target = (staging / m.name).resolve()
                if not str(target).startswith(str(staging.resolve()) + "/") or m.issym() or m.islnk() or m.isdev():
                    sys.exit(f"plugin: refusing unsafe archive member {m.name!r}. {UNTOUCHED}")
            t.extractall(staging, filter="data") if hasattr(tarfile, "data_filter") else t.extractall(staging)   # "data": no setuid or special files (older Pythons without it keep the checks above)
        publish(staging, dest)
    except RestoreFailed as e:
        sys.exit(str(e))
    except (tarfile.TarError, OSError) as e:
        sys.exit(f"plugin: could not install the archive ({e}). {UNTOUCHED}")
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    print(f"verified and extracted to {dest}/package. ./guarded start will load it automatically (use --no-plugins to skip).")


if __name__ == "__main__":
    main()
