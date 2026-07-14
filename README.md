# claude_bundle

Portable Claude Code bundle with isolated account profiles and shared conversation/resume state.

The bundle is designed to be copied or cloned to a different directory without editing hard-coded paths. Scripts derive the bundle root from their own location. Runtime links, profile links, and the active-profile link are local/relative.

## Quick Start

Run from the bundle root:

```bash
./bin/claude-profile doctor
./bin/claude-profile list
./bin/claude
```

`doctor` is safe to run often. It checks the runtime hash, repairs profile launchers, creates a local `profiles/current -> default` link if none exists, and reassembles the Claude runtime from tracked split parts when needed.

## Daily Use

Create one profile per Claude subscription account:

```bash
./bin/claude-profile init account-a
./bin/claude-profile run account-a
```

For a profile using an Anthropic-compatible API endpoint, create
`profiles/<name>/.claude/profile.env` (mode `600`) with only these keys:

```text
ANTHROPIC_BASE_URL=https://api.frenzyapis.com
ANTHROPIC_AUTH_TOKEN=<your-token>
ANTHROPIC_MODEL=claude-fable-5
ANTHROPIC_DEFAULT_FABLE_MODEL=claude-fable-5
ANTHROPIC_DEFAULT_OPUS_MODEL=claude-opus-4-8
CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
CLAUDE_CODE_ATTRIBUTION_HEADER=0
CLAUDE_CODE_ENABLE_GATEWAY_MODEL_DISCOVERY=1
```

The wrapper loads this file only for that profile and enables the explicit
provider-environment override gate for that run. The file is ignored by Git
and must never be committed. If `ANTHROPIC_AUTH_TOKEN=` is left empty, an
already-exported token is preserved instead.

Switch accounts:

```bash
./bin/claude-profile switch account-a
./bin/claude
```

Resume with the active account:

```bash
./bin/claude-profile resume
```

Resume with a specific account without changing commands first:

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
- The next API request always uses the currently selected profile/account, even when resuming a shared local conversation.

## Layout

Tracked, safe-to-clone files:

- `bin/claude` - main launcher.
- `bin/claude-profile` - profile manager and safety wrapper.
- `runtime/claude/current` - relative symlink to the bundled Claude runtime version.
- `runtime/claude/versions/*.parts/` - split runtime parts tracked by Git.
- `profiles/.keep`, `profiles/default/.keep`, `shared/claude/.keep`, `backups/.keep` - empty placeholders only.

Local-only files ignored by Git:

- `profiles/current` - active profile symlink, generated locally.
- `profiles/<name>/` - account login state and credentials.
- `shared/claude/**` - shared conversation/resume data.
- `backups/**` - profile backups.
- `runtime/claude/versions/2.1.201` - reassembled runtime binary.

## Safety Defaults

- Claude runs with `TZ=JST-9` by default.
- Proxy environment variables are refused unless `CLAUDE_ALLOW_PROXY=1` is set explicitly.
- Claude/Anthropic/provider auth environment overrides are refused unless `CLAUDE_ALLOW_ENV_OVERRIDES=1` is set explicitly.
- External runtimes are refused unless `CLAUDE_ALLOW_EXTERNAL_RUNTIME=1` is set explicitly.
- Auto-updates, package-manager auto-update, official marketplace auto-install, and IDE auto-install are disabled inside Claude subprocesses.
- Profile symlinks must stay inside the profile, except approved links to the bundled runtime and shared Claude state.
- Shared-state symlinks must stay inside `shared/claude/`.

See `SECURITY.md` for the detailed model.

## Clone Or Move

After cloning or moving the bundle:

```bash
./bin/claude-profile doctor
./bin/claude --version
```

If you cloned a fresh copy, there are no real accounts in it. Add accounts with `init` or import a profile explicitly.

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
