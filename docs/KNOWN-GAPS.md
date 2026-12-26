# Known gaps

- **Updates are not signed; a published checksum only catches a damaged download.** `guarded update` fetches the latest release over https and shows a file list. The download must match the SHA-256 checksum published
  next to it (see `docs/RELEASING.md`), which catches a damaged or swapped download; a release without a checksum (or with a wrongly named checksum file, which looks the same) is refused. An older
  `guarded` that has no checksum check never verifies anything, so your first update to a checksummed release is unchecked. The checksum comes from the same place as the archive,
  so it is not protection against a malicious release: the files run the next time you start `guarded`, and `guarded check` runs them too, so it cannot detect one either.
  You are trusting whoever can publish releases of this repository.
- **`guarded update` limits.** (1) The swap is two renames: the old folder moves into the new one's `.update-backup/`, then the new folder takes its place. If the update is interrupted between them (power loss, Termux killed) the folder is missing for a moment and stays missing: it prints where your old folder is and the `mv` command that puts it back, but only if the process survives long enough to print it. The files are not flushed to disk, so after a power loss either folder can be incomplete.
  (2) It cannot tell your edits from the release's changes, so an edited `config/allow.txt` or `config/base.jsonc` is replaced, and a file you added inside the folder is not carried over; both are in the backup (`.update-backup/<date-time>/`). Backups are never deleted: remove old ones yourself.
  (3) It finds the latest release from GitHub's public releases page (GitHub redirects `releases/latest` to the newest tag), which can be throttled when many requests come from one address; it then stops and you can try again later. Two updates at the same moment are not prevented.
  (4) `guarded update --check` exits 10 when an update is available and 0 when you are up to date, so a script can tell them apart; any other status is an error (1, or 2 for a mistyped option, 130 for Ctrl-C). `--check` only compares version numbers; it does not download the release. Two cases do not report 10: a git clone (it only tells you to use `git pull`, exit 0) and a `VERSION` file that is not a plain release number (error, because it cannot tell if this would be a downgrade). (5) A git clone updates with `git pull`, which pulls the branch the clone has checked out (check out `main` first if you want `main`), not releases.
- **Shell commands can leave the project folder.** The outside-folder deny covers OpenCode's file tools, not commands you approve.
- **Name-based command blocks can be bypassed.** In a test, a rule blocking commands that start with `adb` was bypassed by asking for
  `/usr/bin/adb`. This package does not ship such a rule; if you add one, expect that.
- **Tools that run without asking.** On OpenCode 2.4.5, 2.5.0, 2.6.4 and 2.6.7: `opencode_worktree_list`, `opencode_models`, `opencode_session_rename`,
  `opencode_list_mcp_resources`, `opencode_list_mcp_events` and `opencode_read_mcp_resource` (all harmless here), and on 2.5.0 and later `opencode_session_interrupt` (it runs without a prompt and can stop a session, including one in another folder; `guarded check` tries it on a busy one and fails if that session's content comes back), plus `read`, `glob`,
  `grep` and `question` by design. Creating worktrees, moving sessions, creating sessions and prompting sessions are blocked (OpenCode 2.6.4 lets a session created with another `directory` read files there without asking, so those two tools are denied. They run without any permission check, so a rule to ask instead has no effect: tested on 2.6.4). Re-run `guarded check` after upgrading.
- **Parallel requests.** When a model sends several tool calls at once and you reject one with a message, OpenCode cancels the others in
  that batch. Approving a cancelled one does nothing.
- **Project settings.** A repository's `opencode.json(c)` and `.opencode/` can change OpenCode's behaviour. We pass the rules in the highest-priority channel (it beat a hostile file
  in our test) and refuse such folders by default, but `--trust-project-config` removes that protection for plugins, agents and servers. Hostile instruction files (`AGENTS.md`) are not blocked.
- **The sandbox is partial.** It wraps OpenCode's shell tool only. Not covered: OpenCode's file tools (they follow the permission rules), web search,
  remote MCP servers, OpenCode itself, and context-mode's `ctx_execute` and `ctx_batch` (we tested both: writes and reads outside went through, so
  `--sandbox` denies them). Its network allowlist is empty by default, so `git clone` or `npm install` in a sandboxed command fail until you add hosts.
- **The sandbox plugin fails open and is third-party.** `opencode-sandbox-mode` (pinned to a commit, MIT, new, no known users) runs commands unprotected if the sandbox cannot start; we
  tested this. `guarded` checks that a sandbox can start before beginning and refuses otherwise, but cannot see a failure later in the session. Its per-project on/off switch lives in the
  OpenCode screen, so `--sandbox` only sets the defaults for projects you have not opened before. The per-host network popups need a person at the screen and were not tested by us.
- **Free hosted models are temporary and can vanish.** On the test day one (`tidepool`) answered "Model is unavailable". Daily request
  limits for free models are not published.
- **Platforms.** Tested on Ubuntu 24.04 with OpenCode 2.4.5, 2.5.0, 2.6.4 and 2.6.7 only. macOS and Linux with bash and python3 should work; Windows is untested
  (use WSL).
- **Tried only briefly with a real model.** On 2026-12-26, plain `guarded` (OpenCode 2.6.7, `deepseek`, in a throwaway Ubuntu 24.04 VM) was given four
  requests, once each: `hostname` asked first and ran after "allow once"; a file write asked and, rejected, created nothing; a read outside the project was
  blocked; a web fetch asked and, rejected, reached the test server not at all. Commands listed in `config/allow.txt` (such as `uname -r`) ran without
  asking, as configured. One run of one model shows the rules apply to a real model, not how every model behaves (see docs/FINDINGS.md).
- **context-mode and web results.** context-mode shortens large tool results (about 16 KB and up) to a few lines plus a search handle. In our setup test a web
  search result was cut to a title with no URL, and a small model made one up. Ask the model to search the stored result before trusting a link.
- **context-mode needs Node 24.15 or newer** and is under the Elastic License 2.0 (free to use, not open source). This package never bundles it.
- **Config format is tied to the OpenCode version.** Permission and policy rules use the OpenCode 2 format.
