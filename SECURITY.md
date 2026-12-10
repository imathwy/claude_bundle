# Claude Bundle Security Model

Use this entry point:

```bash
./bin/claude
```

Run the health check before using a copied bundle:

```bash
./bin/claude-profile doctor
```

Current safety gates:

- Bundle root, `bin/`, `profiles/`, `backups/`, and runtime directories are mode `700`.
- The active profile link is generated locally, ignored by Git, relative, and must resolve under `profiles/`.
- Conversation and resume directories are shared under `shared/claude/`; credentials such as `.claude.json` and `.claude/.credentials.json` remain per-profile and are not shared.
- The Claude runtime link is relative and must resolve under `runtime/claude/`.
- `CLAUDE_REAL_BIN` cannot point outside the bundle unless `CLAUDE_ALLOW_EXTERNAL_RUNTIME=1` is set explicitly.
- Real proxy variables are refused by default: `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`, `NO_PROXY`, and common prefixed forms such as `GLOBAL_AGENT_HTTP_PROXY`.
- Claude/Anthropic/provider environment overrides are refused by default, including `ANTHROPIC_*`, `CLAUDE_*`, `AWS_*`, `BEDROCK_*`, `VERTEX_*`, and `GOOGLE_APPLICATION_CREDENTIALS`.
- The exact `CLAUDE_CODE_SSE_PORT` variable injected by IDE extensions is allowed and preserved for local IDE transport. It does not enable other `CLAUDE_*` or provider/auth overrides.
- A profile-local `.claude/profile.env` may contain only the documented Anthropic-compatible API and model keys; it is mode `600`, ignored by Git, and authorizes only the keys explicitly declared by that profile. It never enables the blanket external-environment override switch.
- Claude runs with `TZ=JST-9` by default.
- The bundled Claude runtime requires a SHA-256 sidecar file and is verified before every execution, including MCP initialization. Missing, malformed or mismatched hashes are errors.
- If the runtime binary is absent after a Git clone, `doctor` reassembles it from tracked split parts and verifies the complete part manifest and final SHA-256 before atomic publication. Concurrent launchers serialize reassembly with a persistent local lock.
- Each profile gets `~/.local/bin/claude` as a relative symlink to the bundled runtime, so Claude Code internal checks do not depend on an external install.
- Claude subprocesses export `DISABLE_AUTOUPDATER=1`, `DISABLE_UPDATES=1`, `CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE=0`, `CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL=1`, and `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1` to reduce automatic downloads into profiles.
- Imported profiles are checked before copying or initializing anything; they are copied into this bundle, not linked to the source path. Shared state is fully checked before migration, and conflicting session/task files are never overwritten. Migration is serialized across launchers; stop any legacy process still writing unshared data first.
- Imported profiles reject symlinks that point outside the profile, except uv's cached `archive-v0/<entry>/bin/python*` and temporary `builds-v0/.tmp<id>/bin/python*` links to executable system Python interpreters under `/usr/bin` or `/usr/local/bin`, and `.local/bin/lean`/`.local/bin/lake` links to executable tools under the explicitly selected `ELAN_HOME` (or the invoking account’s `.elan`) tree.
- Claude temporary task output links under `.cache/tmp/claude-<uid>/<project>/<session>/tasks/<agent>.output` may point only to the corresponding `projects/<project>/<session>/subagents/agent-<agent>.jsonl` inside shared state. For Claude worktree agents, the shared project directory can also be named `<project>--claude-worktrees-<name>` with the same agent ID. The temporary session ID may differ from the transcript session ID after resume; the resolved target must still have exactly the documented project/session/subagents/agent layout. This also permits dangling links to logs that have been removed. Other temporary symlink escapes remain rejected.
- Codex helper links under `.codex/tmp/{arg0,arg0-linux}/codex-arg*/` are accepted only for `apply_patch`, `applypatch`, `codex-linux-sandbox` and `codex-execve-wrapper`. Their resolved target must be an existing executable `bin/codex` in the sibling `codex_bundle/runtime/codex/versions/<version>/` or `codex_bundle/.work/runtime-cache-<uid>/<version>/`. Other Codex paths, missing/non-executable targets and links resolving outside these runtime locations remain rejected. Validation leaves the helper links and their targets unchanged.
- Shared conversation state rejects symlinks that point outside `shared/claude/`.

Explicit override switches:

```bash
CLAUDE_ALLOW_PROXY=1
CLAUDE_ALLOW_EXTERNAL_RUNTIME=1
CLAUDE_ALLOW_ENV_OVERRIDES=1
```

Do not set these unless you intentionally want to weaken the default safety model.

Sensitive data:

- `profiles/` contains login state and credentials. Only `profiles/.keep` and `profiles/default/.keep` should be tracked.
- `profiles/current` is a local active-profile symlink and must not be tracked.
- `shared/claude/` contains conversation history, resume state, tasks, file history, shell snapshots, and downloads. Only `shared/claude/.keep` should be tracked.
- `backups/` contains full profile backups. Only `backups/.keep` should be tracked.
- Keep the whole bundle private if you keep real profiles or shared conversations inside it.
- Do not force-add ignored files from `profiles/`, `shared/claude/`, or `backups/`.

These checks protect accidental path escape and account mix-ups for one owner.
Shared conversations are intentionally visible to all profiles in this bundle.
They do not form a security boundary between untrusted operating-system users.
Proxy/provider refusal diagnostics list variable names only, never their values.
