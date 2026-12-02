# Existing projects, and what to adopt instead of building

Compiled 2026-12-02 from GitHub search (rate-limited and noisy), a web search, and the projects' own READMEs. **We read them; we have not
run them.** Most are weeks or months old with few users, so none of this is a quality ranking.

## 1. OS sandbox for approved commands (our biggest gap: an approved command runs as you)
| Project | Licence | What it is |
|---|---|---|
| HendrikPetertje/opencode-sandbox-mode | MIT | OpenCode 2 plugin; macOS Seatbelt or Linux bubblewrap; per-project settings in the TUI; **network "ask" mode** with a popup per host |
| isanchez31/opencode-sandbox-plugin (`opencode-sandbox` on npm) | MIT | Plugin for OpenCode 2.2.6+; Seatbelt or bubblewrap; deny-read rules for SSH keys and cloud credentials; Windows unsupported |
| ottnorml/Hamza-Abili_opencode-sandbox | MIT | Plugin for OpenCode 1 and 2; **fails closed** if the sandbox cannot start; network denied by default |
| wrapper scripts (opencodebox, ocs, agent-sandbox), a microVM launcher (agents-sandbox) | various | run the whole OpenCode process in bubblewrap or a VM |

**We tested two of them (2026-12-02, Ubuntu 24.04, bubblewrap 0.9.0, fake-model harness, the same four commands).** Without a sandbox an approved command wrote outside the
project folder, read a protected folder and reached the internet.

| | opencode-sandbox (isanchez31) | opencode-sandbox-mode (HendrikPetertje) |
|---|---|---|
| Write inside the project folder | works | works |
| Write outside | blocked | blocked |
| Read a protected folder | blocked | blocked |
| Network | blocked (proxy answered 403) | blocked (names would not resolve) |
| Install | npm; the version can be pinned (tested 0.7.0) | `git clone`; pin a commit (tested 5bb76f4) |
| Settings | a JSON file or environment variable outside the project | mostly picked per project inside the TUI; defaults via plugin options |
| If the sandbox cannot start | **enforce mode blocks the command** (tested); permissive mode runs it unprotected (tested) | **pauses about 10 seconds, then runs the command unprotected** (tested) |
| Network "ask" popups | no (allowlist only) | yes (needs a TUI session; not tested) |
| Needs | bubblewrap or macOS | bubblewrap or macOS, a Nerd Font |

**Decision (2026-12-02): integrate `opencode-sandbox-mode`.** Its per-host network popups and per-project settings suit running the tool from any folder, it also locks OpenCode's config and
git hooks against sandboxed commands, and it is built for OpenCode 2. Its weakness is that it fails open, so `guarded --sandbox` runs a real bubblewrap (or macOS) test first and refuses
to start if it fails. `opencode-sandbox` remains the better choice if you want a fail-closed sandbox with no popups.

**Both plugins have the same limit:** they wrap OpenCode's shell tool only. With context-mode loaded, its `ctx_execute` and `ctx_batch` wrote outside the
project folder and read a protected folder anyway. Denying those two tools closed the hole in our test (context-mode's own indexing tool refused a path
outside the project).

## 2. Command allow rules ("always allow", done safely)
| Project | Licence | What it is |
|---|---|---|
| sezaakgun/yolonot | Apache-2.0 | Go tool: `.yolonot` file with `deny > ask > allow` rules evaluated before any model call, a shell parser, 24 agents including OpenCode 2 |
| berget-ai/guardrails-md | MIT | OpenCode plugin: a decision model ("System One") judges every bash command first, so your commands go to that model; writes are judged, not hard-blocked |

**Recommendation:** use `config/allow.txt` for a handful of exact commands. If you want a real rule engine, evaluate yolonot instead of extending ours
(check first whether its optional judge chain sends commands to a model).

## 3. Switching models and providers
| Project | Licence | What it is |
|---|---|---|
| farion1231/cc-switch | MIT | desktop app (Windows, macOS, Linux): one-click provider switching and MCP/skills management for several agents including OpenCode, 90+ presets. Its README carries referral links for a provider. |
| cheaper-inference/OmniRoute | MIT | a gateway with one endpoint for hundreds of providers, many with free tiers; you bring your own accounts |
| OpenCode itself | MIT | `/connect`, `/models` and the model flag already switch models |

These do not enforce which providers may receive data, show each provider's data terms, or test the guards. Reading what they store (API keys) is on you.
**Recommendation:** keep our alias list and policy (small), and use cc-switch or OmniRoute only if a user wants a GUI or a many-provider gateway.

## 4. What nobody seems to offer in one place (so this is the value of our repo)
A starter set that: allows only named providers; lists each free model's stated data terms; ships a fake-model audit that finds tools which run without
asking; and documents a reviewing playbook with measured results. Searches were not exhaustive; if you find one, adopt it.

## Proposed shape of a public repo
Thin: the config presets, model table, audit, playbook and findings, plus documented, tested instructions for combining with a sandbox plugin and
context-mode. Everything else points to the projects above.
