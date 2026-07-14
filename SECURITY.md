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
- A profile-local `.claude/profile.env` may contain only the documented Anthropic-compatible API and model keys; it is mode `600`, ignored by Git, and enables provider overrides only when that profile is run.
- Claude runs with `TZ=JST-9` by default.
- The bundled Claude runtime has a SHA-256 sidecar file and `doctor` verifies it.
- If the runtime binary is absent after a Git clone, `doctor` reassembles it from tracked split parts and checks the SHA-256 before use.
- Each profile gets `~/.local/bin/claude` as a relative symlink to the bundled runtime, so Claude Code internal checks do not depend on an external install.
- Claude subprocesses export `DISABLE_AUTOUPDATER=1`, `DISABLE_UPDATES=1`, `CLAUDE_CODE_PACKAGE_MANAGER_AUTO_UPDATE=0`, `CLAUDE_CODE_DISABLE_OFFICIAL_MARKETPLACE_AUTOINSTALL=1`, and `CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1` to reduce automatic downloads into profiles.
- Imported profiles are copied into this bundle; they are not linked to the source path.
- Imported profiles reject symlinks that point outside the profile, except uv's cached `bin/python*` links to executable system Python interpreters under `/usr/bin` or `/usr/local/bin`, and `.local/bin/lean`/`.local/bin/lake` links to executable tools under the user's trusted `.elan/toolchains/` tree.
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
