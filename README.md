# claude_bundle

Portable Claude Code bundle with isolated account profiles and shared conversation/resume state.

The bundle targets Linux x86-64 and can be copied or cloned to a different directory without editing machine-specific paths. Host prerequisites are Bash 4.4+, GNU coreutils (including `realpath`, `sha256sum` and `mv`), `flock`, `tar`, and Python 3.10+. Python uses only its standard library for safe state migration; no Python packages are required. Scripts derive the bundle root from their own location. Runtime links, profile links, and the active-profile link are local/relative.

## Quick Start

Run from the bundle root:

```bash
./bin/claude-profile doctor
./bin/claude-profile list
./bin/claude
```

`doctor` verifies the runtime before executing it, checks paths before migrating state, repairs profile launchers, and creates a local `profiles/current -> default` link if none exists. Missing runtimes are reassembled under a lock, with every split part and the final binary verified before publication. A corrupt existing binary is refused; preserve it for inspection before explicitly removing/reassembling it.

## Daily Use

Create one profile per Claude subscription account:

```bash
./bin/claude-profile init account-a
./bin/claude-profile run account-a
```

For a profile using an Anthropic-compatible API endpoint, create
`profiles/<name>/.claude/profile.env` (mode `600`) with only these keys:

```text
ANTHROPIC_BASE_URL=https://your-provider.example
ANTHROPIC_AUTH_TOKEN=<your-token>
ANTHROPIC_MODEL=<provider-model-id>
CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
CLAUDE_CODE_ATTRIBUTION_HEADER=0
CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY=1
```

The wrapper loads this file only for that profile. Only keys explicitly declared
in it are authorized; unrelated inherited provider credentials or AWS/Claude
settings are still rejected. The file is ignored by Git and must never be
committed. If `ANTHROPIC_AUTH_TOKEN=` is explicitly left empty, that one exported
token is preserved instead. This is an intentional credential inheritance choice.

Whitespace, blank lines, comments and CRLF are accepted. Values are literal:
`$VARIABLE`, command substitutions and backticks are never evaluated. `export`
and unknown keys are errors. The additional supported keys are
`ANTHROPIC_API_KEY` (empty clears it), `ANTHROPIC_DEFAULT_FABLE_MODEL`,
`ANTHROPIC_DEFAULT_OPUS_MODEL`, `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS` and the
three `CLAUDE_CODE_*` settings shown above. Model names and provider-specific
options must be supported by your provider/runtime.

Switch accounts:

```bash
./bin/claude-profile switch account-a
./bin/claude
```

Resume with the active account:

```bash
./bin/claude-profile resume
```

Resume with a specific account without switching the active account:

```bash
./bin/claude-profile resume account-b
```

## Lean LSP MCP

Every profile automatically registers the `lean-lsp` stdio MCP server using
`uvx lean-lsp-mcp`. New profiles receive the same user-scope entry on first
initialization. The `uvx` executable is a host prerequisite; run
`uvx --version` before starting Claude and install `uv` if it is missing.

## Shared Conversations

Login/auth state is per profile, but conversation and resume state is shared. This lets different accounts see the same local conversation list and resume data.

```bash
./bin/claude-profile init account-a
./bin/claude-profile init account-b

./bin/claude-profile run account-a
./bin/claude-profile resume account-a

./bin/claude-profile run account-b
./bin/claude-profile resume account-b
```

Important distinction:

- Credentials live under `profiles/<name>/` and are not shared.
- Conversations, resume state, tasks, file history, shell snapshots, and downloads live under `shared/claude/` and are shared.
- The next API request uses the selected profile/account, including its explicitly configured API settings, even when resuming a shared local conversation.
- During first migration, different files with the same session/task path cause an error; both originals remain available. Reconcile the collision explicitly before retrying. Identical files can merge, and `history.jsonl` combines complete lines without duplicating identical entries.
- Migration is serialized across bundle launchers. Stop older Claude processes that still write an unshared profile directory before importing/migrating it.
- This is one owner's multi-account convenience bundle, not isolation between mutually untrusted users.

## Layout

Tracked, safe-to-clone files:

- `bin/claude` - main launcher.
- `bin/claude-profile` - profile manager and safety wrapper.
- `lib/shared_state.py` - standard-library, conflict-preserving conversation migration.
- `tests/` - offline synthetic-account regression tests.
- `runtime/claude/current` - relative symlink to the bundled Claude runtime version.
- `runtime/claude/versions/*.parts/` - split runtime parts tracked by Git.
- `profiles/.keep`, `profiles/default/.keep`, `shared/claude/.keep`, `backups/.keep` - empty placeholders only.

Local-only files ignored by Git:

- `profiles/current` - active profile symlink, generated locally.
- `profiles/<name>/` - account login state and credentials.
- `shared/claude/**` - shared conversation/resume data.
- `backups/**` - profile backups.
- `runtime/claude/versions/<version>` - reassembled runtime binaries; split parts and SHA sidecars are tracked.

## Safety Defaults

- Claude runs with `TZ=JST-9` by default.
- Proxy environment variables are refused unless `CLAUDE_ALLOW_PROXY=1` is set explicitly.
- Claude/Anthropic/provider auth environment overrides are refused unless `CLAUDE_ALLOW_ENV_OVERRIDES=1` is set explicitly.
- IDE-injected `CLAUDE_CODE_SSE_PORT` is accepted and preserved without enabling `CLAUDE_ALLOW_ENV_OVERRIDES`. Other provider/auth overrides remain checked.
- External runtimes are refused unless `CLAUDE_ALLOW_EXTERNAL_RUNTIME=1` is set explicitly.
- Auto-updates, package-manager auto-update, official marketplace auto-install, and IDE auto-install are disabled inside Claude subprocesses.
- Profile symlinks must stay inside the profile, except the documented runtime,
  shared-state and toolchain links. When Codex runs under a Claude profile's
  `HOME`, its temporary helper links may point to an installed or cached runtime
  in the sibling `codex_bundle`. Only known helper names and executable runtime
  targets are accepted; the launcher preserves those links.
- Shared-state symlinks must stay inside `shared/claude/`.

See `SECURITY.md` for the detailed model.

## Clone Or Move

After cloning or moving the bundle:

```bash
./bin/claude-profile doctor
./bin/claude --version
```

If you cloned a fresh copy, there are no real accounts in it. Add accounts with `init` or import a profile explicitly.

Only the current pinned runtime is tracked in the current tree. When updating,
replace the runtime whitelist in `.gitignore`, the `runtime/claude/current` link,
and the SHA-256 manifest together; remove older split parts from the tracked tree.
Locally retained old binaries may still be used by running sessions and are not
included in the repository's current tree.

For a small fresh clone that excludes historical runtime objects, use:

```bash
git clone --depth 1 https://github.com/imathwy/claude_bundle.git
```

A full clone retains older runtimes in Git history.

## Import And Backup

Import an existing Claude home into a new local profile:

```bash
./bin/claude-profile import account-a ../existing-claude-home
```

Back up the active profile credentials:

```bash
./bin/claude-profile backup
```

Backups contain credentials. Keep them private. Shared conversations are not inside profile backups; they live under `shared/claude/`.

## Before Pushing

Run these checks before every push:

```bash
git status -sb --ignored=matching
git ls-files profiles shared backups
./bin/claude-profile doctor
```

The tracked profile/shared/backup files should only be placeholders, not real account or conversation data. Do not force-add ignored files from `profiles/`, `shared/claude/`, or `backups/`.

## Workspace storage instructions

`CLAUDE.md` contains the bundle-wide storage policy. The launcher appends it to
Claude's system prompt on every launch, including when launched from another
project. `AGENTS.md` records the same requirement for repository maintenance.
Downloads, builds, logs, backups, caches and temporary files should stay in the
persistent workspace whenever possible, avoiding `/tmp`, `/var/tmp` and `/root`.
The launcher sets `TMPDIR`, `TMP` and `TEMP` to the selected profile's
`.cache/tmp`; its existing account-specific `HOME` and XDG directories are retained.

The pinned default runtime is Claude Code **2.1.337**. This is a reproducible
bundled version, not a claim about the latest upstream release. Restart existing
windows to load launcher and system-instruction changes. The 2.1.337 Linux x64
binary was extracted from the official `@anthropic-ai/claude-code-linux-x64`
npm package after verifying its published SHA-512 integrity; the bundle records
the extracted binary and split parts with SHA-256 sidecars.

## Offline regression checks

```bash
python3 -B -m unittest discover -s tests -v
bash -n bin/claude bin/claude-profile
sha256sum -c MANIFEST.sha256
```

Tests use fake runtimes and synthetic profiles under `.work/`; they do not use
real accounts, read login credentials or make paid model calls. The manifest
covers tracked source and split artifacts, so it also works before reassembly.

`run --version` / `resume --help` forward flags to the active profile. `current`
is also a run alias and cannot be used to create an account. Both the default
active link and `CLAUDE_ACTIVE_PROFILE_LINK` stay relative when the bundle moves.
An explicitly approved external runtime works without a bundled binary; a
sidecar, when present, must still verify.
