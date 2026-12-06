# What leaves your computer

| Path | When | What is sent |
|---|---|---|
| **Hosted model** (anything except `--local`) | every request | everything the agent reads: your prompts, file contents, command output, screen text, names of other people it sees |
| **Local model** (`--local`, Ollama on this machine) | never | nothing leaves; Ollama must be installed and running on 127.0.0.1 |
| Web search (on by default; `--no-web` turns it off) | when you approve a search | the query and your IP address, to search.parallel.ai |
| `guarded update` and `guarded plugin` downloads | when you run them | your IP address and the name `guarded-opencode`, to api.github.com, github.com, codeload.github.com and GitHub's release-file host (githubusercontent.com): up to three requests per update (release lookup, checksum, archive; each download may be redirected to GitHub's file host); an up-to-date run makes only the lookup (plugins: the npm registry); nothing from your projects |
| Any command or script you approve | when you approve | whatever it can read and send; approvals are not a sandbox |
| OpenCode itself | not audited | updates, sharing and warming are switched off; that is not proof of silence |

## What the free OpenCode models say they do with data (OpenCode's Zen documentation, read 2026-12-02)
OpenCode says all of its models are hosted in the US and EU.

| Alias | Statement |
|---|---|
| deepseek | zero-retention provider; not used for training |
| hy4 | zero-retention provider; not used for training |
| beam | not used for training; retained 30 days for safety |
| iceman, seaglass | collected data is retained and used to improve the model |
| big-pickle | collected data may be used to improve the model |
| flint | may be used to improve the model; retained 30 days |
| nemotron-vl, nemotron-lightning | NVIDIA trial endpoints: use is logged for security and to improve NVIDIA products; do not submit personal or confidential data |
| mimo | "collecting feedback"; not listed among the retention exceptions |

These are the providers' own statements, not something we verified. They can change; the free offers are temporary.
Other hosted providers have their own terms: read them before using `--allow-provider`.

**Other people's data:** if the agent can see a contact list, messages or notifications, those people's details go to the provider too.
Pick a zero-retention model, or a local one, for anything involving them.
