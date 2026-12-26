# guarded-opencode

Run [OpenCode](https://opencode.ai) (an AI coding agent that works in your terminal) with **approvals switched on, a clean environment and a model you
choose**, so you can try free hosted models, other cloud models or a local model without handing an agent the keys to your computer.

It works like Claude Code: **`cd` into a project and type `guarded`.** The folder you are in is the project.

You get:
- **One command, no setup per project.** `guarded` starts with a free model; `guarded --model iceman` or `guarded --local qwen3.5:4b` switches.
- **Guard rules** that make every shell command, file edit and unknown tool ask first, and block the few OpenCode tools that never ask.
- **Protection against a hostile project.** A repository can carry its own OpenCode settings that switch the guards off. These rules still hold, and the tool refuses to start in such a folder unless you say so.
- **An auto-approve switch that keeps the deny rules** (`guarded --auto`), for when asking every time is too slow.
- **A table of what each free model's provider says it does with your data.**
- **A self-test** (`guarded check`) that proves the rules work on your machine, using a fake model, so nothing leaves it.
- **Optional extras:** an OS sandbox for shell commands (`--sandbox`) and the context-mode plugin, both installed by you, never silently.

> **Be honest with yourself about what this is.** Approvals are not a sandbox: a command you approve runs as you. The optional sandbox covers only
> part of the picture. A hosted model receives everything the agent reads. Read "Limits" below before you use it on anything private.

Status: a draft built and tested on one Ubuntu laptop. Licence: MIT (see `LICENSE`).

## Why use this instead of plain OpenCode?
We measured it. Out of the box, **OpenCode 2.4.2 does not ask before most things.** With none of our rules, a fake model's tool calls ran like this:

| Tool call | Plain OpenCode 2.4.2 | With guarded |
|---|---|---|
| Run a shell command | **runs, no prompt** | asks |
| Write or edit a file | **runs, no prompt** | asks |
| Read any file on your computer (`/etc/hostname`) | **runs, no prompt** | blocked outside the project |
| Fetch a web page | **runs, no prompt** | asks |
| OpenCode's JavaScript tool (it can use the network) | **runs, no prompt** | blocked |
| Start a subagent | **runs, no prompt** | blocked |
| Create a worktree, or move a session to another folder (even `/etc`) | **runs, no prompt** | blocked |
| Web search, ask-the-user | asks | asks |
| A project's own `opencode.jsonc` that allows everything | **overrides the rules** | cannot (rules are passed in the channel that beats it) |
| Use any provider you have set up | allowed | only the one you name |

The ask-first behaviour is configuration anyone could write. What this tool adds is that the configuration is tested (`guarded check`), packaged so you cannot forget a piece,
and includes what testing found: tools that never ask, a project file that switches the rules off, and context-mode tools that escape an OS sandbox.

## What you need

| You need | Why | Check |
|---|---|---|
| Linux or macOS 12.3 or newer (Windows: use WSL, untested) | the launcher is a bash script | `bash --version` |
| **OpenCode 2** (tested 2.4.5, 2.5.0, 2.6.4 and 2.6.7) | the agent. These rules are written for version 2 and may not work on 1.x | `opencode --version` |
| `python3` | renders the config and runs the self-test | `python3 --version` |
| `curl`, `tar`, `gzip`, `sha256sum` (macOS: `shasum`) | only for `guarded update` | `curl --version` |
| Optional: Node 24.15 or newer | only for the context-mode plugin | `node --version` |
| Optional: bubblewrap (Linux), `git`, a Nerd Font | only for `--sandbox` (macOS has its own sandbox) | `bwrap --version`, `git --version` |
| Optional: Ollama | only for local models | `ollama --version` |

Install OpenCode 2 first, before anything else here:

```bash
curl -fsSL https://opencode.ai/v2/install | bash
```

Then **open a new terminal** so `opencode` is on your `PATH`, and check that `opencode --version` says 2.x. **Do not use `curl -fsSL https://opencode.ai/install | bash` (no `/v2/`): that
installs OpenCode 1, which these rules do not support** (`guarded` refuses to start on 1.x). If you already have 1.x, run `opencode upgrade --major`.
The docs are at https://opencode.ai/docs. **This tool never uses `sudo` and installs nothing without telling you.**

## Get it
```bash
git clone https://github.com/djhighmass/guarded-opencode.git
cd guarded-opencode
./guarded install
```
`./guarded install` adds one thing: a link named `guarded` in `~/.local/bin` pointing at this folder, so you can run it from anywhere. It will tell you if `~/.local/bin`
is not on your `PATH` and show the line to add. Undo it any time with `guarded uninstall`. (Prefer not to? Run `/path/to/guarded-opencode/guarded` directly instead.)

## First run
1. **Check the guards.** `guarded check` takes a few minutes and should end with three `PASS` lines. It starts OpenCode with a pretend model that tries every tool,
   then again inside a folder with a hostile settings file and with auto-approve on, and confirms nothing runs without asking (except harmless read-only tools, which it lists).
2. **See your choices.** `guarded models` lists the model names and what each provider says it does with your data.
3. **Try it in a throwaway folder.**
   ```bash
   mkdir ~/guarded-try && cd ~/guarded-try
   guarded
   ```
   It opens OpenCode with the default free model (`deepseek`). No account was needed for the free models when we tested. If a model answers "unavailable",
   free models come and go: quit and try another (`guarded --model hy4`).
4. **Approve with care.** Whenever the agent wants to run a command, edit a file or use a tool, OpenCode asks: **Allow once**, **Always allow** or **Reject**.
   Use Tab or the arrow keys to pick, Enter to confirm. Read the *whole* command first. See "Approvals" below.
5. **Quit** OpenCode the way it tells you on screen. `guarded reset` deletes the tool's history, settings and sign-ins (never your project files).

From then on: `cd ~/my-project && guarded`.

## Which folder counts as the project
The folder you run `guarded` from. Everything the agent does is anchored there, and OpenCode's file tools are limited to it (edits still ask).
Two safety rules apply before it starts:
- **It refuses your home folder and system folders** (`/`, `/etc`, `/usr`, ...): everything in them would become "the project". `cd` into a project, or use `--allow-any-folder` if you must.
- **It refuses a folder that has its own OpenCode settings** (`opencode.json`, `opencode.jsonc` or a `.opencode/` folder, in the folder or any parent).
  We tested a project file that tries to allow everything: it overrides settings stored in the usual place, so these rules are also passed in the one channel that beats it, and
  the self-test checks that. But such a folder can still add plugins, agents and servers that run code without asking. Read the files; if you trust them, run `guarded --trust-project-config`.

An `AGENTS.md` in your project is read by OpenCode as instructions. Anyone who wrote it can influence the model, so treat a repository you did not write as untrusted.

## Choose a model
| You want | Command |
|---|---|
| A free hosted model | `guarded --model deepseek` (also `iceman`, `hy4`, `beam`, ...) |
| Any model OpenCode lists | `guarded oc -- models` to list, then `guarded --model opencode/<id>` |
| Another provider (OpenRouter, ...) | `guarded --model openrouter/<id> --allow-provider openrouter`, then sign in with `/connect` inside OpenCode. You pay that provider, and it receives everything the agent reads. |
| A local model (nothing leaves your machine) | Start Ollama yourself with `OLLAMA_CONTEXT_LENGTH=65536 ollama serve`, then `guarded --local qwen3.5:4b`. On a CPU-only laptop it is slow. |

**Switching inside a session:** type `/models` in OpenCode and pick another free model. We checked that the picker lists only the free OpenCode
models and that the switch takes effect (the status bar changed). Other providers do not appear until you start with `--allow-provider`. We did not
re-run the guard tests after a switch, but the rules are set for the whole session and do not depend on the model. Check the data terms first: a switch
can move what the agent has already read to a provider that keeps it.

**Continuing an earlier session:** `guarded resume` starts OpenCode with `/sessions` already typed in: press Enter and OpenCode's own list of this folder's earlier sessions opens (type to search, pick any, newest first). Inside OpenCode, ctrl+a widens the list to other projects, and OpenCode remembers that choice for later runs, so look at the hint at the bottom of the list ("current directory" means it is widened) before you pick. guarded does not check the settings of those other folders, so only pick sessions of projects you trust. A resumed session keeps the model it used (switch with `/models`); `--model` only sets the default. Other options (`--local`, `--allow-provider`, `--sandbox`) apply to this run, so repeat them if the session used them.

**Check the data terms before you choose a hosted model.** `deepseek` and `hy4` say they keep nothing and do not train on it. `iceman`, `seaglass` and
`big-pickle` say they keep or use what you send; the NVIDIA `nemotron` models log it and say not to send personal data. These are the providers' own statements
(OpenCode's documentation, 2026-12-02), not something we verified, and the free offers are temporary. Details: `docs/PRIVACY.md`.

In our tests `deepseek` and `iceman` followed the rules best; the table is in `docs/FINDINGS.md`. Small samples, so treat it as a starting point.

## Approvals: how to use them well
- **Read the whole command or script.** For `ctx_execute` and `ctx_batch` (context-mode), click the tool line to see the code, and read the second prompt too: they ask twice.
- **Reject anything wider than the task**: all notifications, every installed app, your home folder, environment variables, files outside the project, `sudo`.
  Say why in one sentence; the model usually adapts. If it tries again in another form, stop it.
- **"Always allow" saves the tool's proposed patterns for the project** (for the shell a pattern like `adb *`; for code tools a whole language), so later matching calls run unseen.
  The safer way to get the same convenience is `config/allow.txt` in this tool's folder: one narrow shell pattern per line (a small starter set is included). Rules there are
  rendered before the deny rules, so denied tools stay denied. `guarded reset` clears saved approvals.
- **The final answer is a claim, not proof.** Compare it with what the tools actually returned.
- The full playbook, with examples from real tests, is `docs/REVIEWING.md`.

## Auto-approve, and why there is no Y/N/A key
- **`guarded --auto`** is OpenCode's own switch: every request that is not explicitly denied is approved without asking. **Deny rules still hold.** We tested it against a client that says yes
  to everything: the JavaScript tool, subagents, worktree and session-move tools and file tools outside the project stayed blocked, and `guarded check` re-tests this every time.
  The banner reminds you what is still enforced. Without `--sandbox`, an approved shell command runs as you, so the safest pairing is **`guarded --auto --sandbox`**.
- **Switch while running:** OpenCode's command palette (`ctrl+p`) has "Enable/Disable auto-approve permissions" (from OpenCode's documentation; we did not test the palette item).
- **Single-key Y / N / A is not available.** The prompt reads Allow once, Always allow, Reject. In our test of the real screen, Tab or the arrows choose and Enter confirms
  (Enter on the default means Allow once); pressing `y`, `a` or `n` did nothing. OpenCode documents no way to rebind these keys. A Cursor-style prompt would need a plugin or an upstream change.

## Web search
On by default and it **asks before every search**. The query leaves your computer for `search.parallel.ai` when you approve, and can contain details the model picked
up from your files. `guarded --no-web` turns it off.

## Optional: run shell commands in an OS sandbox (`--sandbox`)
Without it, an approved command runs as you. With it, OpenCode's shell commands run inside the third-party
[`opencode-sandbox-mode`](https://github.com/HendrikPetertje/opencode-sandbox-mode) plugin (MIT, pinned to a commit): bubblewrap on Linux, Seatbelt on macOS.
- **Install it (asks before downloading, needs `git`):** `guarded plugin sandbox-mode`. Then `guarded --sandbox`.
- **What you get:** commands can write only inside the project, cannot read credential folders (`config/sandbox.json` lists them), and **outbound network asks per host**: a
  popup in OpenCode lets you allow or block each new host, with allow and block lists. OpenCode's own config and the project's git hooks are read-only to sandboxed commands.
- **It can fail open, so we check first.** If the sandbox cannot start, this plugin pauses a few seconds and then runs the command **unprotected** (we tested it). So before starting,
  `guarded` runs a real bubblewrap (or macOS) test and **refuses to start** if it fails. A failure in the middle of a session would still run unprotected: watch the sandbox icon in
  OpenCode's footer (red means "on but could not start").
- **Settings live per project, inside OpenCode.** `--sandbox` sets the defaults for projects you have not opened before. If you switch the sandbox off for a project in the OpenCode screen (`/sandbox`), it stays off there.
- Needs bubblewrap on Linux (installed by you: `sudo apt install bubblewrap`) or nothing extra on macOS, plus a Nerd Font in your terminal for the icons.
- **It covers only OpenCode's shell tool.** Its file tools, web search and OpenCode itself are not sandboxed, and **context-mode's `ctx_execute` and `ctx_batch` run outside it**
  (we tested both plugins: they wrote outside the project and read a protected folder), so `--sandbox` denies those two tools. context-mode's search and index tools still work.
- `guarded check --sandbox` proves it on your machine: write inside works, write outside is blocked, a protected folder is unreadable, the network is closed (it creates and removes marker files in your home folder).
- The other plugin we tested, `opencode-sandbox`, fails closed but has no per-host prompts; see `docs/ALTERNATIVES.md`.

### Ubuntu 24.04 AppArmor
Ubuntu 24.04 stops ordinary programs, `bwrap` included, from creating the user namespaces a sandbox needs, so `--sandbox` refuses to start (`bwrap: setting up uid map:
Permission denied`). Ubuntu ships an AppArmor profile that allows it for `bwrap` only and denies capabilities to what runs inside; the restriction stays on for other programs.

First run `ls /etc/apparmor.d/*bwrap*`. If it lists a file that you did not put there by following these steps, this machine already has a `bwrap` policy: leave it alone, run only `sudo apt install bubblewrap` and `guarded check --sandbox`, and do not use the undo steps.
```sh
sudo apt install bubblewrap apparmor-profiles
sudo cp /usr/share/apparmor/extra-profiles/bwrap-userns-restrict /etc/apparmor.d/
sudo apparmor_parser -r /etc/apparmor.d/bwrap-userns-restrict
guarded check --sandbox
```
It applies to every user of `bwrap` on the machine. To undo it, **first close every `guarded --sandbox` session**: one that is still running can carry on without the sandbox.
```sh
sudo apparmor_parser -R /etc/apparmor.d/bwrap-userns-restrict
sudo rm /etc/apparmor.d/bwrap-userns-restrict
```
Tested on Ubuntu 24.04 with bubblewrap 0.9.0. Avoid turning the restriction off system-wide (`kernel.apparmor_restrict_unprivileged_userns=0`): that lifts it for every program.

## Optional: context-mode
context-mode keeps large tool output (including web search results) out of the model's context and stores it locally for search. It is **not bundled**: its licence
(Elastic License 2.0) is free to use but is not open source, and it needs Node 24.15 or newer.
- `guarded plugin context-mode --check` (or `... check`) compares the npm registry with our pinned version and SHA-512. It downloads nothing.
- If Node is missing or older than the plugin needs, both commands print a one-line warning first.
- `guarded plugin context-mode` shows what it will fetch, asks, verifies the checksum and unpacks into this tool's data folder only. No `sudo`, nothing is run.
- After that, `guarded` loads it automatically (`--no-plugins` skips it). Re-run `guarded check`.
- Side effect: results over about 16 KB are cut very short. In our test a web search result lost its URLs and a small model invented one. Ask it to search the stored result.

## Where things are kept
`guarded where` shows it. History, settings, sign-ins and downloaded plugins live in `~/.local/share/guarded-opencode` (set `GUARDED_STATE` to change it), separate from your normal OpenCode setup.
Nothing is written into your project folders by this tool.

## Limits (read before relying on it)
- **Approved commands are not sandboxed** unless you use `--sandbox`, and then only OpenCode's shell tool is. Details: `docs/GUARDS.md`, `docs/KNOWN-GAPS.md`.
- **A hosted model sees everything the agent reads**, including other people's names and messages if it can see them.
- **Models sometimes ask for more than the task needs, and sometimes misreport what they did.** The guards check actions, not claims.
- New OpenCode versions can add tools that do not ask. Re-run `guarded check` after every update.
- Tested only on Ubuntu 24.04, with OpenCode 2.4.5, 2.5.0, 2.6.4 and 2.6.7 (the measurements above were made on 2.4.2). The rules, the audit and the sandbox were tested; a real model has been tried through this launcher only briefly (see `docs/KNOWN-GAPS.md`).

## Update and uninstall
- **Update OpenCode** the way its documentation says, then run `guarded check` again.
- **Update this tool.** If you installed with `git clone` (as under "Get it"), run `git pull --ff-only` in the folder (with `main` checked out): that follows the `main` branch, not releases, and `guarded update` just tells you so.
  If you have a plain copy without git (for example your friend downloaded the files), use `guarded update`. It looks up the latest tagged release (like `v0.2.0`; it never follows the `main` branch), downloads it and its SHA-256 checksum, lists every file that is
  new or different, and asks before it changes anything (`guarded update --check` only looks, and exits with status 10 if a newer release exists and 0 if you are up to date (a git clone is not checked: it exits 0); any other status is an error; `--yes` skips the question). It unpacks the release next to this folder and swaps it in, so it needs to be able to write beside this folder. It never deletes anything, and the updater itself never runs what it downloaded. But the next time you start `guarded` it runs those files, and so does `guarded check`, so
  `guarded check` cannot catch a bad release (still run it: it catches honest mistakes). If you installed with `git clone`, it tells you to use `git pull` instead.
  **If you edited a file inside this folder** (for example `config/allow.txt` or `config/base.jsonc`), the update replaces it with the release's version. Your whole old folder is kept
  in `.update-backup/<date-time>/` inside the new one, so you can restore your edit, or any file of yours the release does not contain. Your history, sign-ins, saved settings and plugins live outside this folder and are not touched.
  Releases are not signed. `guarded update` checks the download against the SHA-256 checksum published with the release (a release without one is refused); that only catches a damaged or swapped download, not a malicious publisher. The protection is https, that checksum, the list it shows you, and your trust in whoever can publish releases of this repository, as when you first downloaded it.
- **Uninstall:** `guarded uninstall` (removes the link), `guarded reset --all` (removes history and downloaded plugins), then delete this folder. It changed nothing else.
  (OpenCode, Ollama and bubblewrap are yours to remove separately.)

## Troubleshooting
| Problem | Try |
|---|---|
| `guarded: command not found` | run `./guarded install` from the tool's folder and add `~/.local/bin` to your `PATH` as it says |
| `OpenCode not found` | install OpenCode 2, or set `OPENCODE_BIN=/path/to/opencode` |
| A warning about the OpenCode version | the rules target OpenCode 2; on other versions run `guarded check` and read the result |
| "refusing to start in your home folder" | `cd` into a project folder first |
| "this folder (or a parent) has its own OpenCode settings" | Read the files it lists before doing anything. A `~/.opencode` folder in your home that holds only `bin` (where OpenCode's installer puts the program) is not flagged; do not delete it, that removes OpenCode. If it is flagged, anything else in it counts, even a stray `.DS_Store`: `ls -A ~/.opencode` shows what. If you trust what you find, run again with `--trust-project-config`. |
| "this folder has its own OpenCode settings" | read them; if you trust them, `guarded --trust-project-config` |
| `provider ... is not allowed yet` | add `--allow-provider <id>` and sign in with `/connect` |
| "Model is unavailable" | free models come and go; try another name from `guarded models` |
| A local model times out | the first reply on a CPU can take several minutes; the timeouts are already lengthened |
| `guarded check` fails | a tool ran without asking. A new OpenCode version is the usual cause (the output shows your version). Do not use the tool until you know why; open an issue with the output |
| `--sandbox` refuses to start | it needs a working bubblewrap: install it, or on Ubuntu 24.04 and later see [Ubuntu 24.04 AppArmor](#ubuntu-2404-apparmor). Also run `guarded plugin sandbox-mode` once |

## What is in the folder
| Path | Purpose |
|---|---|
| `guarded` | the launcher |
| `VERSION` | the release number, used by `guarded update` (must match the release tag) |
| `bin/` | helpers: `render.py` (builds the settings), `plugin.py` (pinned plugin installer), `sandbox_check.py` (sandbox self-test), `update.sh` (`guarded update`) |
| `config/base.jsonc` | the guard rules (edit here, never the generated copy) |
| `config/AGENTS.md` | the short instructions the agent always sees |
| `config/models.tsv` | model names and each provider's stated data terms |
| `config/allow.txt` | your own narrow "always allow" shell patterns |
| `config/sandbox.json` | options for the sandbox plugin (protected folders, network mode) |
| `config/plugins.tsv` | pinned plugins: context-mode (checksum) and the sandbox plugin (commit) |
| `checks/` | the fake-model audit and its test calls, and `update_test.py` (tests for `guarded update`), `launcher_test.py` (tests for the settings-folder check) and `plugin_test.py` (tests for `guarded plugin`) |
| `.github/workflows/tests.yml` | runs the no-network tests on every pull request and push to `main` (not `guarded check`, which needs OpenCode) |
| `docs/` | `GUARDS`, `REVIEWING`, `PRIVACY`, `KNOWN-GAPS`, `ALTERNATIVES`, `FINDINGS`, `RELEASING` (for the maintainer), [`VM-CHECKS`](docs/VM-CHECKS.md) (run the real checks in a throwaway VM) |

## Contributing
This overlaps with other people's work: sandboxes, rule engines and model switchers (`docs/ALTERNATIVES.md`). If one of them does something here better, we would rather
point to it than rebuild it. Issues and corrections are welcome.
