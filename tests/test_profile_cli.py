"""Offline public-CLI regressions; never touches real accounts or Claude binaries.

Run: python3 -B -m unittest discover -s tests -p test_profile_cli.py -v
All synthetic bundles and temporary state live under .work/tests-20261113.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
TEST_ROOT = REPO / ".work" / "tests-20261113"
ENV_KEYS = (
    "HOME", "TMPDIR", "TMP", "TEMP", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
    "XDG_DATA_HOME", "ANTHROPIC_MODEL", "ANTHROPIC_BASE_URL",
    "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY", "AWS_ACCESS_KEY_ID",
    "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_ALLOW_ENV_OVERRIDES", "CLAUDE_CODE_SSE_PORT",
)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SyntheticBundle:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True)
        shutil.copytree(REPO / "bin", root / "bin")
        if (REPO / "lib").is_dir():
            shutil.copytree(REPO / "lib", root / "lib", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copy2(REPO / "CLAUDE.md", root / "CLAUDE.md")
        self.versions = root / "runtime" / "claude" / "versions"
        self.versions.mkdir(parents=True)
        self.runtime = self.versions / "0.0.0-test"
        self.runtime.write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\nfrom pathlib import Path\n"
            "log_path = Path(os.environ['PROFILE_TEST_LOG'])\n"
            f"keys = {ENV_KEYS!r}\n"
            "record = {'argv': sys.argv[1:], 'env': {k: os.environ.get(k) for k in keys}}\n"
            "with log_path.open('a') as out:\n"
            " out.write(json.dumps(record) + '\\n')\n"
            "if sys.argv[1:3] == ['mcp', 'add']:\n"
            " p = Path(os.environ['HOME']) / '.claude.json'\n"
            " p.write_text(json.dumps({'mcpServers': {'lean-lsp': {'command': 'synthetic'}}}))\n"
            "elif '--version' in sys.argv:\n"
            " print('synthetic Claude runtime 0.0.0-test')\n"
        )
        self.runtime.chmod(0o700)
        self.payload = self.runtime.read_bytes()
        self.sidecar = Path(str(self.runtime) + ".sha256")
        self.sidecar.write_text(f"{digest(self.payload)}  {self.runtime.name}\n")
        (self.versions.parent / "current").symlink_to("versions/" + self.runtime.name)
        (root / "profiles").mkdir()
        self.host = root.parent / (root.name + "-host")
        self.host.mkdir()
        (self.host / "tmp").mkdir()
        (self.host / "cache").mkdir()
        self.env = {
            "PATH": os.pathsep.join(dict.fromkeys([str(Path(sys.executable).parent), "/usr/bin", "/bin"])),
            "HOME": str(self.host), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
            "TMPDIR": str(self.host / "tmp"), "TMP": str(self.host / "tmp"),
            "TEMP": str(self.host / "tmp"), "XDG_CACHE_HOME": str(self.host / "cache"),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PROFILE_TEST_LOG": str(root.parent / (root.name + "-calls.jsonl")),
        }

    def profile(self, name="alice", *, mcp=True):
        p = self.root / "profiles" / name
        (p / ".claude").mkdir(parents=True)
        if mcp:
            (p / ".claude.json").write_text('{"mcpServers":{"lean-lsp":{}}}\n')
        return p

    def call(self, *args, env=None, frontend=False):
        return subprocess.run(
            [str(self.root / "bin" / ("claude" if frontend else "claude-profile")), *args],
            cwd=self.root, env={**self.env, **(env or {})}, text=True,
            capture_output=True, timeout=25,
        )

    def calls(self):
        p = Path(self.env["PROFILE_TEST_LOG"])
        return [json.loads(line) for line in p.read_text().splitlines()] if p.exists() else []

    def make_parts(self):
        self.runtime.unlink()
        parts = Path(str(self.runtime) + ".parts")
        parts.mkdir()
        midpoint = len(self.payload) // 2
        entries = []
        for number, data in enumerate((self.payload[:midpoint], self.payload[midpoint:])):
            name = f"part-{number:02d}"
            (parts / name).write_bytes(data)
            entries.append(f"{digest(data)}  {name}\n")
        (parts / "MANIFEST.sha256").write_text("".join(entries))
        return parts


def tree_state(root: Path):
    """Inspect only fixture-owned paths without following symlinks."""
    result = {}
    if not root.exists():
        return result
    for p in sorted(root.rglob("*")):
        key = str(p.relative_to(root))
        if p.is_symlink():
            result[key] = ("symlink", os.readlink(p))
        elif p.is_file():
            result[key] = ("file", p.read_bytes())
        elif p.is_dir():
            result[key] = ("dir",)
    return result


class ProfileCliTests(unittest.TestCase):
    def setUp(self):
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="case-", dir=TEST_ROOT)
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name)
        self.bundle = SyntheticBundle(self.base / "portable bundle")

    def ok(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def refused(self, result):
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def normal_calls(self, bundle=None):
        return [x for x in (bundle or self.bundle).calls() if x["argv"][:2] != ["mcp", "add"]]

    def instruction_args(self, bundle=None):
        b = bundle or self.bundle
        return ["--append-system-prompt", (b.root / "CLAUDE.md").read_text().rstrip("\n")]

    def test_run_keeps_arguments_and_appends_bundle_instructions(self):
        b = self.bundle
        home = b.profile()
        args = ["--print", "one argument with spaces", "--model", "synthetic", "literal;$HOME"]
        self.ok(b.call("run", "alice", "--", *args))
        call = self.normal_calls()[0]
        self.assertEqual(call["argv"], self.instruction_args() + args)
        self.assertEqual(call["env"]["HOME"], str(home))

    def test_resume_named_and_active_preserves_arguments(self):
        b = self.bundle
        b.profile()
        self.ok(b.call("switch", "alice"))
        self.ok(b.call("resume", "alice", "--", "session-123", "--print"))
        self.ok(b.call("resume", "--", "session-456"))
        self.assertEqual(self.normal_calls()[0]["argv"], self.instruction_args() + ["--resume", "session-123", "--print"])
        self.assertEqual(self.normal_calls()[1]["argv"], self.instruction_args() + ["--resume", "session-456"])

    def test_flag_first_run_and_resume_use_active_profile(self):
        b = self.bundle
        b.profile()
        self.ok(b.call("switch", "alice"))
        self.ok(b.call("run", "--version"))
        self.ok(b.call("resume", "--help"))
        self.ok(b.call("--print", "frontend arguments", frontend=True))
        self.assertEqual(self.normal_calls()[0]["argv"], self.instruction_args() + ["--version"])
        self.assertEqual(self.normal_calls()[1]["argv"], self.instruction_args() + ["--resume", "--help"])
        self.assertEqual(self.normal_calls()[2]["argv"], self.instruction_args() + ["--print", "frontend arguments"])

    def test_custom_active_link_and_relocation(self):
        b = self.bundle
        b.profile()
        active = b.root / "selection" / "active"
        env = {"CLAUDE_ACTIVE_PROFILE_LINK": str(active)}
        self.ok(b.call("switch", "alice", env=env))
        self.assertTrue(active.is_symlink())
        self.assertFalse(Path(os.readlink(active)).is_absolute())
        self.assertEqual(active.resolve(), b.root / "profiles" / "alice")
        moved = self.base / "relocated bundle"
        shutil.move(str(b.root), moved)
        b.root = moved
        env["CLAUDE_ACTIVE_PROFILE_LINK"] = str(moved / "selection" / "active")
        self.ok(b.call("run", "--", "--print", "relocated", env=env))
        self.assertEqual(self.normal_calls()[0]["env"]["HOME"], str(moved / "profiles" / "alice"))

    def test_current_is_an_alias_but_not_a_new_profile_name(self):
        b = self.bundle
        b.profile()
        self.ok(b.call("switch", "alice"))
        self.ok(b.call("run", "current", "--", "--version"))
        self.refused(b.call("init", "current"))
        self.assertEqual((b.root / "profiles" / "current").resolve(), b.root / "profiles" / "alice")
        fresh = SyntheticBundle(self.base / "reserved-current")
        self.refused(fresh.call("init", "current", env={"CLAUDE_ACTIVE_PROFILE_LINK": str(fresh.root / "selection" / "active")}))
        self.assertFalse((fresh.root / "profiles" / "current").exists())
        self.assertEqual(fresh.calls(), [])

    def test_mcp_and_run_keep_home_temp_and_xdg_under_profile(self):
        b = self.bundle
        self.ok(b.call("init", "alice"))
        self.ok(b.call("run", "alice", "--", "--version"))
        home = b.root / "profiles" / "alice"
        calls = b.calls()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["argv"][:2], ["mcp", "add"])
        for call in calls:
            env = call["env"]
            self.assertEqual(env["HOME"], str(home))
            for key in ["TMPDIR", "TMP", "TEMP"]:
                self.assertEqual(env[key], str(home / ".cache" / "tmp"), (key, env))
            self.assertEqual(env["XDG_CACHE_HOME"], str(home / ".cache"))
            self.assertEqual(env["XDG_CONFIG_HOME"], str(home / ".config"))
            self.assertEqual(env["XDG_DATA_HOME"], str(home / ".local" / "share"))

    def test_profile_env_trims_whitespace_and_crlf_without_evaluating_shell(self):
        b = self.bundle
        home = b.profile()
        marker = self.base / "must-not-exist"
        literal = f"$(touch {marker}); `touch {marker}` $HOME"
        (home / ".claude" / "profile.env").write_bytes(
            (" \t# synthetic provider\r\n\t \r\n  ANTHROPIC_MODEL = \"fixture model\"  \r\n"
             f"ANTHROPIC_BASE_URL='{literal}'\r\n").encode()
        )
        self.ok(b.call("run", "alice", "--", "--version"))
        self.assertFalse(marker.exists())
        env = self.normal_calls()[0]["env"]
        self.assertEqual(env["ANTHROPIC_MODEL"], "fixture model")
        self.assertEqual(env["ANTHROPIC_BASE_URL"], literal)

    def test_invalid_profile_env_lines_fail_before_runtime(self):
        for number, line in enumerate(["  UNKNOWN_KEY=value", " export ANTHROPIC_MODEL=x", "  this is not an assignment"]):
            with self.subTest(line=line):
                b = SyntheticBundle(self.base / f"invalid-{number}")
                home = b.profile()
                (home / ".claude" / "profile.env").write_text("ANTHROPIC_MODEL=ok\n" + line + "\n")
                self.refused(b.call("run", "alice", "--", "--version"))
                self.assertEqual(b.calls(), [])

    def test_profile_env_does_not_whitelist_unrelated_external_credentials(self):
        for number, name in enumerate(["AWS_ACCESS_KEY_ID", "CLAUDE_CODE_USE_BEDROCK"]):
            with self.subTest(name=name):
                b = SyntheticBundle(self.base / f"external-env-{number}")
                home = b.profile()
                (home / ".claude" / "profile.env").write_text("ANTHROPIC_MODEL=synthetic\n")
                self.refused(b.call("run", "alice", "--", "--version", env={name: "synthetic-only"}))
                self.assertEqual(b.calls(), [])

    def test_empty_auth_token_explicitly_inherits_only_that_declared_key(self):
        b = self.bundle
        home = b.profile()
        (home / ".claude" / "profile.env").write_text('ANTHROPIC_AUTH_TOKEN=""\nANTHROPIC_MODEL=synthetic\n')
        self.ok(b.call("run", "alice", "--", "--version", env={"ANTHROPIC_AUTH_TOKEN": "synthetic-inherited-token"}))
        self.assertEqual(self.normal_calls()[0]["env"]["ANTHROPIC_AUTH_TOKEN"], "synthetic-inherited-token")
        count = len(b.calls())
        self.refused(b.call("run", "alice", "--", "--version", env={"ANTHROPIC_AUTH_TOKEN": "synthetic-inherited-token", "AWS_ACCESS_KEY_ID": "unrelated"}))
        self.assertEqual(len(b.calls()), count)

    def test_custom_shared_root_is_a_control_not_an_auth_override(self):
        b = self.bundle
        home = b.profile()
        custom = self.base / "explicit-custom-conversations"
        self.ok(b.call("run", "alice", "--", "--version", env={"CLAUDE_SHARED_ROOT": str(custom)}))
        self.assertEqual((home / ".claude" / "sessions").resolve(), custom / "sessions")

    def test_explicit_external_profiles_root_preserves_selected_home(self):
        b = self.bundle
        profiles = self.base / "explicit-profile-root"
        env = {"CLAUDE_PROFILES_ROOT": str(profiles)}
        self.ok(b.call("init", "alice", env=env))
        self.ok(b.call("run", "alice", "--", "--version", env=env))
        self.assertEqual(self.normal_calls()[0]["env"]["HOME"], str(profiles / "alice"))

    def test_default_shared_parent_symlink_is_rejected_before_writes(self):
        for number, command in enumerate([("run", "alice", "--", "--version"), ("init", "bob")]):
            with self.subTest(command=command):
                b = SyntheticBundle(self.base / f"parent-link-{number}")
                b.profile(mcp=False)
                outside = self.base / f"outside-shared-parent-{number}"
                outside.mkdir()
                (outside / "sentinel").write_text("keep parent")
                (b.root / "shared").symlink_to(outside)
                before = tree_state(outside)
                self.refused(b.call(*command))
                self.assertEqual(tree_state(outside), before)
                self.assertEqual(b.calls(), [])

    def test_corrupted_executable_runtime_is_rejected_before_mcp(self):
        b = self.bundle
        home = b.profile(mcp=False)
        b.runtime.write_bytes(b.payload + b"\n# hash corruption\n")
        self.refused(b.call("run", "alice", "--", "--version"))
        self.assertEqual(b.calls(), [])
        self.assertFalse((home / ".claude.json").exists())

    def test_valid_runtime_parts_reassemble_and_execute(self):
        b = self.bundle
        b.profile()
        b.make_parts()
        self.ok(b.call("run", "alice", "--", "--version"))
        self.assertEqual(b.runtime.read_bytes(), b.payload)
        self.assertEqual(len(self.normal_calls()), 1)

    def test_parts_manifest_path_escape_is_rejected_before_assembly(self):
        b = self.bundle
        b.profile(mcp=False)
        parts = b.make_parts()
        outside = self.base / "outside-parts-input"
        outside.write_bytes(b"fixture outside boundary")
        relative = os.path.relpath(outside, parts)
        with (parts / "MANIFEST.sha256").open("a") as out:
            out.write(f"{digest(outside.read_bytes())}  {relative}\n")
        self.refused(b.call("run", "alice", "--", "--version"))
        self.assertFalse(b.runtime.exists())
        self.assertEqual(b.calls(), [])
        self.assertEqual(outside.read_bytes(), b"fixture outside boundary")

    def test_symlinked_part_outside_runtime_is_rejected(self):
        b = self.bundle
        b.profile(mcp=False)
        parts = b.make_parts()
        part = parts / "part-00"
        outside = self.base / "outside-part"
        outside.write_bytes(part.read_bytes())
        part.unlink()
        part.symlink_to(outside)
        self.refused(b.call("run", "alice", "--", "--version"))
        self.assertFalse(b.runtime.exists())
        self.assertEqual(b.calls(), [])

    def test_runtime_current_escape_cannot_reassemble_outside_bundle(self):
        b = self.bundle
        b.profile(mcp=False)
        b.make_parts()
        outside = self.base / "outside-runtime"
        parts = Path(str(outside) + ".parts")
        parts.mkdir()
        (parts / "part-00").write_bytes(b.payload)
        (parts / "MANIFEST.sha256").write_text(f"{digest(b.payload)}  part-00\n")
        Path(str(outside) + ".sha256").write_text(f"{digest(b.payload)}  {outside.name}\n")
        current = b.versions.parent / "current"
        current.unlink()
        current.symlink_to(outside)
        before = tree_state(parts)
        self.refused(b.call("run", "alice", "--", "--version"))
        self.assertFalse(outside.exists())
        self.assertEqual(tree_state(parts), before)
        self.assertEqual(b.calls(), [])

    def test_profile_escaping_symlinks_fail_before_scaffold_or_mcp(self):
        for number, rel in enumerate([".claude", ".cache", ".config", ".local", ".claude.json"]):
            with self.subTest(path=rel):
                b = SyntheticBundle(self.base / f"profile-link-{number}")
                home = b.profile(mcp=False)
                outside = self.base / f"outside-{number}"
                outside.mkdir()
                (outside / "sentinel").write_text("unchanged")
                link = home / rel
                if link.exists():
                    shutil.rmtree(link)
                target = outside / "config.json" if rel == ".claude.json" else outside
                if rel == ".claude.json":
                    target.write_text('{"original":true}')
                link.symlink_to(target)
                before = tree_state(outside)
                self.refused(b.call("run", "alice", "--", "--version"))
                self.assertEqual(tree_state(outside), before)
                self.assertEqual(b.calls(), [])

    def test_shared_escape_fails_before_profile_mcp_or_shared_writes(self):
        b = self.bundle
        b.profile(mcp=False)
        shared = b.root / "shared" / "claude"
        shared.mkdir(parents=True)
        outside = self.base / "outside-shared"
        outside.mkdir()
        (outside / "sentinel").write_text("keep")
        (shared / "projects").symlink_to(outside)
        before = tree_state(outside)
        self.refused(b.call("run", "alice", "--", "--version"))
        self.assertEqual(tree_state(outside), before)
        self.assertEqual(b.calls(), [])

    def test_import_escape_is_rejected_before_destination_scaffold_or_mcp(self):
        b = self.bundle
        incoming = self.base / "synthetic-import"
        incoming.mkdir()
        outside = self.base / "outside-import"
        outside.mkdir()
        (outside / "sentinel").write_text("keep")
        (incoming / ".claude").symlink_to(outside)
        before = tree_state(outside)
        self.refused(b.call("import", "alice", str(incoming)))
        self.assertEqual(tree_state(outside), before)
        self.assertEqual(b.calls(), [])
        self.assertFalse((b.root / "profiles" / "alice").exists())

    def test_import_excludes_old_external_launcher_without_touching_it(self):
        b = self.bundle
        incoming = self.base / "normal-import"
        (incoming / ".local" / "bin").mkdir(parents=True)
        (incoming / ".local" / "share" / "claude").mkdir(parents=True)
        (incoming / ".claude").mkdir()
        (incoming / ".claude.json").write_text('{"mcpServers":{"lean-lsp":{}}}')
        old = self.base / "old-system-runtime"
        old.write_text("#!/bin/sh\nexit 73\n")
        old.chmod(0o700)
        original, mode = old.read_bytes(), old.stat().st_mode
        (incoming / ".local" / "bin" / "claude").symlink_to(old)
        old_versions = self.base / "old-versions"
        old_versions.mkdir()
        (old_versions / "sentinel").write_text("excluded runtime")
        (incoming / ".local" / "share" / "claude" / "versions").symlink_to(old_versions)
        (incoming / ".elan").symlink_to(old_versions)
        self.ok(b.call("import", "alice", str(incoming)))
        home = b.root / "profiles" / "alice"
        self.assertEqual((home / ".local" / "bin" / "claude").resolve(), b.runtime)
        self.assertFalse((home / ".elan").exists())
        self.assertFalse((home / ".local" / "share" / "claude" / "versions").exists())
        self.assertEqual(old.read_bytes(), original)
        self.assertEqual(old.stat().st_mode, mode)
        self.assertEqual((old_versions / "sentinel").read_text(), "excluded runtime")
        self.assertEqual((incoming / ".local" / "bin" / "claude").resolve(), old)
        self.ok(b.call("run", "alice", "--", "--version"))
        self.assertEqual(len(self.normal_calls()), 1)

    def test_import_still_rejects_external_local_parent_directory(self):
        b = self.bundle
        incoming = self.base / "bad-local-parent-import"
        incoming.mkdir()
        outside = self.base / "external-local-parent"
        (outside / "bin").mkdir(parents=True)
        (outside / "bin" / "claude").write_text("do not import")
        (incoming / ".local").symlink_to(outside)
        before = tree_state(outside)
        self.refused(b.call("import", "alice", str(incoming)))
        self.assertEqual(tree_state(outside), before)
        self.assertFalse((b.root / "profiles" / "alice").exists())
        self.assertEqual(b.calls(), [])

    def test_session_conflict_preflights_all_directories_and_preserves_both(self):
        b = self.bundle
        home = b.profile()
        local = home / ".claude"
        shared = b.root / "shared" / "claude"
        for root in [local, shared]:
            (root / "projects").mkdir(parents=True)
            (root / "tasks").mkdir()
        (local / "projects" / "unique.jsonl").write_text("must not be moved before checking tasks")
        (local / "tasks" / "same.json").write_text('{"profile":1}')
        (shared / "tasks" / "same.json").write_text('{"shared":2}')
        before_local, before_shared = tree_state(local), tree_state(shared)
        self.refused(b.call("run", "alice", "--", "--version"))
        self.assertEqual(tree_state(local), before_local)
        self.assertEqual({k: v for k, v in tree_state(shared).items() if k != ".migration.lock"}, before_shared)
        self.assertEqual(self.normal_calls(), [])

    def test_concurrent_profiles_cannot_overwrite_conflicting_shared_session(self):
        b = self.bundle
        profiles = {name: b.profile(name) for name in ("alice", "bob")}
        for name, home in profiles.items():
            sessions = home / ".claude" / "sessions"
            sessions.mkdir()
            (sessions / "same.jsonl").write_text(name + " original\n")
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = {name: pool.submit(b.call, "run", name, "--", "--version") for name in profiles}
            results = {name: future.result() for name, future in futures.items()}
        winners = [name for name, result in results.items() if result.returncode == 0]
        self.assertEqual(len(winners), 1, {name: (r.returncode, r.stderr) for name, r in results.items()})
        winner = winners[0]
        loser = next(name for name in profiles if name != winner)
        shared = b.root / "shared" / "claude" / "sessions" / "same.jsonl"
        self.assertEqual(shared.read_text(), winner + " original\n")
        loser_sessions = profiles[loser] / ".claude" / "sessions"
        self.assertFalse(loser_sessions.is_symlink())
        self.assertEqual((loser_sessions / "same.jsonl").read_text(), loser + " original\n")
        self.assertTrue((profiles[winner] / ".claude" / "sessions").is_symlink())
        self.assertEqual(len(self.normal_calls()), 1)

    def test_distinct_history_lines_merge_once_and_preserve_both_accounts(self):
        b = self.bundle
        home = b.profile()
        local = home / ".claude" / "history.jsonl"
        shared = b.root / "shared" / "claude" / "history.jsonl"
        shared.parent.mkdir(parents=True)
        local.write_text('{"local":"history"}\n')
        shared.write_text('{"shared":"history"}\n')
        self.ok(b.call("run", "alice", "--", "--version"))
        expected = '{"shared":"history"}\n{"local":"history"}\n'
        self.assertTrue(local.is_symlink())
        self.assertEqual(local.read_text(), expected)
        self.assertEqual(shared.read_text(), expected)
        self.ok(b.call("run", "alice", "--", "--version"))
        self.assertEqual(shared.read_text(), expected)

    def test_history_type_conflict_is_checked_before_any_directory_migration(self):
        b = self.bundle
        home = b.profile()
        local, shared = home / ".claude", b.root / "shared" / "claude"
        (local / "projects").mkdir()
        (local / "projects" / "unique.jsonl").write_text("not yet migrated")
        (local / "history.jsonl").write_text("original history")
        (shared / "history.jsonl").mkdir(parents=True)
        before_local, before_shared = tree_state(local), tree_state(shared)
        self.refused(b.call("run", "alice", "--", "--version"))
        self.assertEqual(tree_state(local), before_local)
        self.assertEqual({k: v for k, v in tree_state(shared).items() if k != ".migration.lock"}, before_shared)
        self.assertEqual(self.normal_calls(), [])

    def test_ide_sse_port_allows_init_run_resume_and_doctor(self):
        b = self.bundle
        env = {"CLAUDE_CODE_SSE_PORT": "62282"}
        self.ok(b.call("init", "alice", env=env))
        self.ok(b.call("switch", "alice"))
        for args in (("run", "alice", "--", "--version"),
                     ("resume", "alice", "--", "--help"), ("doctor",)):
            with self.subTest(args=args):
                self.ok(b.call(*args, env=env))
        self.assertEqual(len(b.calls()), 3)
        for call in b.calls():
            self.assertEqual(call["env"]["CLAUDE_CODE_SSE_PORT"], "62282")
            self.assertIsNone(call["env"]["CLAUDE_ALLOW_ENV_OVERRIDES"])

    def test_ide_sse_port_does_not_allow_other_overrides_or_expose_values(self):
        b = self.bundle
        secret = "synthetic-value-must-not-appear"
        for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "ANTHROPIC_MODEL",
                    "AWS_ACCESS_KEY_ID", "CLAUDE_CODE_USE_BEDROCK",
                    "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_SSE_PORT_EXTRA"):
            with self.subTest(key=key):
                result = b.call("init", "alice", env={"CLAUDE_CODE_SSE_PORT": "62282", key: secret})
                self.refused(result)
                self.assertIn(key + "=<set>", result.stderr)
                self.assertNotIn("CLAUDE_CODE_SSE_PORT=<set>", result.stderr)
                self.assertNotIn(secret, result.stdout + result.stderr)
                self.assertEqual(b.calls(), [])
                self.assertFalse((b.root / "profiles/alice").exists())

    def test_init_rejects_unapproved_external_provider_environment(self):
        b = self.bundle
        self.refused(b.call("init", "alice", env={"AWS_ACCESS_KEY_ID": "synthetic-unapproved-key"}))
        self.assertEqual(b.calls(), [])

    def test_shared_directory_alias_cannot_point_to_a_different_role(self):
        b = self.bundle
        home = b.profile(mcp=False)
        tasks = b.root / "shared" / "claude" / "tasks"
        tasks.mkdir(parents=True)
        (tasks / "original.json").write_text("keep original task")
        (home / ".claude" / "projects").symlink_to(tasks)
        before = tree_state(tasks)
        self.refused(b.call("run", "alice", "--", "--version"))
        self.assertEqual(tree_state(tasks), before)
        self.assertEqual(b.calls(), [])

    def test_claude_task_output_links_allow_run_resume_and_doctor(self):
        b = self.bundle
        home = b.profile()
        tasks = home / ".cache/tmp/claude-0/project with spaces/session-123/tasks"
        tasks.mkdir(parents=True)
        target = b.root / "shared/claude/projects/project with spaces/session-123/subagents/agent-a123.jsonl"
        target.parent.mkdir(parents=True)
        target.write_text("synthetic agent transcript\n")
        (tasks / "a123.output").symlink_to(target)
        worktree = b.root / "shared/claude/projects/project with spaces--claude-worktrees-role-arm"
        worktree_log = worktree / "session-123/subagents/agent-a789.jsonl"
        worktree_log.parent.mkdir(parents=True)
        worktree_log.touch()
        (tasks / "a789.output").symlink_to(worktree_log)
        (tasks / "a790.output").symlink_to(worktree_log.with_name("agent-a790.jsonl"))
        # Old task links can outlive the corresponding log file.
        (tasks / "a456.output").symlink_to(target.with_name("agent-a456.jsonl"))
        (b.root / "profiles/current").symlink_to("alice")
        for args in [("run", "alice", "--", "--version"),
                     ("resume", "alice", "--", "--help"), ("doctor",)]:
            with self.subTest(args=args):
                self.ok(b.call(*args))
        self.assertEqual(target.read_text(), "synthetic agent transcript\n")
        self.assertEqual(len(self.normal_calls()), 2)

    def test_resumed_task_outputs_allow_distinct_cache_and_transcript_sessions(self):
        b = self.bundle
        home = b.profile()
        cache_session = "f0674c6b-0a64-48dc-a3c3-02c6ff7f48e4"
        log_session = "a139dac2-0e73-45a0-b9e3-1d0ca076defb"
        project = "-volume-math-users-zcwang"
        tasks = home / ".cache/tmp/claude-0" / project / cache_session / "tasks"
        tasks.mkdir(parents=True)
        links = {}
        transcripts = {}
        for number, agent in enumerate(("aed3b7d5309474fcb", "ae9b8b806037ccd5a")):
            for suffix in ("", "--claude-worktrees-role-arm"):
                agent_id = agent + ("-worktree" if suffix else "")
                target = b.root / "shared/claude/projects" / (project + suffix) / log_session / "subagents" / f"agent-{agent_id}.jsonl"
                target.parent.mkdir(parents=True, exist_ok=True)
                if number == 0:
                    target.write_text("preserve resumed agent transcript\n")
                    transcripts[target] = target.read_bytes()
                # Cover both live and dangling logs, absolute and relative links.
                link = tasks / f"{agent_id}.output"
                link.symlink_to(os.path.relpath(target, tasks) if suffix else target)
                links[link] = os.readlink(link)
        (b.root / "profiles/current").symlink_to("alice")
        for args in (("resume", "alice", "--", "--help"),
                     ("run", "alice", "--", "--version"), ("doctor",)):
            with self.subTest(args=args):
                self.ok(b.call(*args))
        self.assertEqual(len(self.normal_calls()), 2)
        for link, target in links.items():
            self.assertEqual(os.readlink(link), target)
        for target, content in transcripts.items():
            self.assertEqual(target.read_bytes(), content)

    def test_claude_task_output_links_reject_mismatched_or_external_targets(self):
        b = self.bundle
        home = b.profile(mcp=False)
        tasks = home / ".cache/tmp/claude-0/project/session-123/tasks"
        tasks.mkdir(parents=True)
        shared = b.root / "shared/claude"
        targets = [
            shared / "projects/other--claude-worktrees-role-arm/session-123/subagents/agent-a123.jsonl",
            shared / "projects/project--claude-worktrees-/session-123/subagents/agent-a123.jsonl",
            shared / "projects/project--claude-worktrees-role-arm/nested/session-123/subagents/agent-a123.jsonl",
            shared / "projects/project--claude-worktrees-role-arm/bad_session/subagents/agent-a123.jsonl",
            shared / "projects/project--claude-worktrees-role-arm/session-123/subagents/agent-other.jsonl",
            shared / "projects/project/nested/other-session/subagents/agent-a123.jsonl",
            shared / "projects/project/other-session/subagents/agent-other.jsonl",
            shared / "projects/project-extra/other-session/subagents/agent-a123.jsonl",
            shared / "projects/project/subagents/agent-a123.jsonl",
            shared / "projects/project/session-123/subagents/agent-other.jsonl",
            shared / "history.jsonl",
            b.root / "profiles/bob/.claude/.credentials.json",
            self.base / "outside-agent.jsonl",
        ]
        link = tasks / "a123.output"
        for target in targets:
            with self.subTest(target=target):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text("preserve target")
                link.symlink_to(target)
                result = b.call("run", "alice", "--", "--version")
                self.refused(result)
                self.assertIn("escaping symlink:", result.stderr)
                self.assertEqual(target.read_text(), "preserve target")
                self.assertEqual(b.calls(), [])
                link.unlink()

    def test_claude_task_output_exception_requires_exact_layout_and_containment(self):
        b = self.bundle
        home = b.profile(mcp=False)
        shared = b.root / "shared/claude/projects"
        target = shared / "project/session-123/subagents/agent-a123.jsonl"
        target.parent.mkdir(parents=True)
        target.write_text("preserve transcript")
        for relative in [".cache/tmp/other/project/session-123/tasks/a123.output",
                         ".cache/tmp/claude-0/project/session-123/a123.output",
                         ".cache/tmp/claude-0/project/session-123/tasks/nested/a123.output"]:
            with self.subTest(relative=relative):
                link = home / relative
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(target)
                self.refused(b.call("run", "alice", "--", "--version"))
                self.assertEqual(b.calls(), [])
                link.unlink()
        # A matching-looking shared path must still resolve inside projects.
        outside = self.base / "outside-log.jsonl"
        outside.write_text("preserve external log")
        target.unlink()
        target.symlink_to(outside)
        link = home / ".cache/tmp/claude-0/project/session-123/tasks/a123.output"
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)
        self.refused(b.call("run", "alice", "--", "--version"))
        self.assertEqual(b.calls(), [])
        self.assertEqual(outside.read_text(), "preserve external log")

    def test_uv_build_python_links_allow_run_resume_and_doctor(self):
        b = self.bundle
        home = b.profile()
        interpreter = Path('/usr/bin/python3').resolve()
        self.assertTrue(interpreter.is_file())
        links = {}
        for directory in ('archive-v0/cache-entry', 'builds-v0/.tmpIYtPog'):
            for name in ('python', 'python3', interpreter.name):
                link = home / '.cache/uv' / directory / 'bin' / name
                if link in links:
                    continue
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(interpreter)
                links[link] = os.readlink(link)
        (b.root / 'profiles/current').symlink_to('alice')
        for args in (('run', 'alice', '--', '--version'),
                     ('resume', 'alice', '--', '--help'), ('doctor',)):
            with self.subTest(args=args):
                self.ok(b.call(*args))
        for link, target in links.items():
            self.assertEqual(os.readlink(link), target)

    def test_uv_build_exception_rejects_other_paths_and_targets(self):
        b = self.bundle
        home = b.profile(mcp=False)
        interpreter = Path('/usr/bin/python3').resolve()
        outside = self.base / 'python3'
        outside.write_text('#!/bin/sh\nexit 99\n')
        outside.chmod(0o700)
        valid = '.cache/uv/builds-v0/.tmpIYtPog/bin/python'
        cases = [(valid, outside), (valid, Path('/usr/bin/sh').resolve())]
        cases += [(relative, interpreter) for relative in (
            '.cache/uv/builds-v0/arbitrary/bin/python',
            '.cache/uv/builds-v0/.tmp/bin/python',
            '.cache/uv/builds-v0/.tmpIYtPog/nested/bin/python',
            '.cache/uv/builds-v0/.tmpIYtPog/bin/not-python',
        )]
        for relative, target in cases:
            with self.subTest(relative=relative, target=target):
                link = home / relative
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(target)
                self.refused(b.call('run', 'alice', '--', '--version'))
                self.assertEqual(b.calls(), [])
                link.unlink()

    def codex_runtime_fixture(self, *, cached=False):
        codex = self.base / "codex_bundle"
        directory = ".work/runtime-cache-0" if cached else "runtime/codex/versions"
        runtime = codex / directory / "0.0.0-test/bin/codex"
        runtime.parent.mkdir(parents=True, exist_ok=True)
        runtime.write_text("#!/bin/sh\nexit 97\n")
        runtime.chmod(0o700)
        return runtime

    def test_codex_runtime_helper_links_allow_run_resume_and_doctor(self):
        b = self.bundle
        home = b.profile()
        original_links = {}
        for cached in (False, True):
            runtime = self.codex_runtime_fixture(cached=cached)
            for layout in ("arg0", "arg0-linux"):
                helpers = home / ".codex/tmp" / layout / ("codex-arg0Cache" if cached else "codex-arg0Runtime")
                helpers.mkdir(parents=True)
                for name in ("apply_patch", "applypatch", "codex-linux-sandbox", "codex-execve-wrapper"):
                    link = helpers / name
                    link.symlink_to(runtime)
                    original_links[link] = os.readlink(link)
        (b.root / "profiles/current").symlink_to("alice")
        for args in (("run", "alice", "--", "--version"),
                     ("resume", "alice", "--", "--help"), ("doctor",)):
            with self.subTest(args=args):
                self.ok(b.call(*args))
        self.assertEqual(len(self.normal_calls()), 2)
        for link, target in original_links.items():
            self.assertEqual(os.readlink(link), target)

    def test_codex_helper_exception_rejects_unrelated_paths_and_targets(self):
        b = self.bundle
        home = b.profile(mcp=False)
        runtime = self.codex_runtime_fixture()
        valid_relative = ".codex/tmp/arg0-linux/codex-arg0Test/apply_patch"
        invalid_links = (
            ".codex/other/arg0-linux/codex-arg0Test/apply_patch",
            ".codex/tmp/arg0-linux/not-codex/apply_patch",
            ".codex/tmp/arg0-linux/codex-arg0Test/nested/apply_patch",
            ".codex/tmp/arg0-linux/codex-arg0Test/arbitrary-command",
            ".local/bin/apply_patch",
        )
        invalid_targets = (
            self.base / "outside/bin/codex",
            self.base / "codex_bundle_extra/runtime/codex/versions/test/bin/codex",
            self.base / "codex_bundle/profiles/other/bin/codex",
            self.base / "codex_bundle/.work/runtime-cache-other/test/bin/codex",
            runtime.parent / "codex-code-mode-host",
            runtime.parent / "nested/codex",
        )
        for target in invalid_targets:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("#!/bin/sh\nexit 98\n")
            target.chmod(0o700)
        cases = [(relative, runtime) for relative in invalid_links]
        cases.extend((valid_relative, target) for target in invalid_targets)
        for relative, target in cases:
            with self.subTest(relative=relative, target=target):
                link = home / relative
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(target)
                self.refused(b.call("run", "alice", "--", "--version"))
                self.assertEqual(b.calls(), [])
                self.assertFalse((home / ".claude.json").exists())
                link.unlink()

    def test_codex_helpers_require_live_executable_and_contained_resolution(self):
        b = self.bundle
        home = b.profile(mcp=False)
        runtime = self.codex_runtime_fixture()
        link = home / ".codex/tmp/arg0-linux/codex-arg0Test/apply_patch"
        link.parent.mkdir(parents=True)
        link.symlink_to(runtime)
        runtime.chmod(0o600)
        self.refused(b.call("run", "alice", "--", "--version"))
        runtime.unlink()
        self.refused(b.call("run", "alice", "--", "--version"))
        outside = self.base / "unrelated-executable"
        outside.write_text("#!/bin/sh\nexit 99\n")
        outside.chmod(0o700)
        runtime.symlink_to(outside)
        self.refused(b.call("run", "alice", "--", "--version"))
        self.assertEqual(b.calls(), [])
        self.assertEqual(outside.read_text(), "#!/bin/sh\nexit 99\n")

    def test_doctor_rejects_escape_before_mcp_or_scaffold_writes(self):
        b = self.bundle
        home = b.profile(mcp=False)
        (b.root / "profiles" / "current").symlink_to("alice")
        outside = self.base / "outside-doctor"
        outside.mkdir()
        (outside / "sentinel").write_text("keep")
        (home / ".cache").symlink_to(outside)
        before = tree_state(outside)
        self.refused(b.call("doctor"))
        self.assertEqual(tree_state(outside), before)
        self.assertEqual(b.calls(), [])

    def test_identical_session_files_can_merge_without_duplicate_history(self):
        b = self.bundle
        home = b.profile()
        local, shared = home / ".claude", b.root / "shared" / "claude"
        content = '{"same":"fixture"}\n'
        for root in [local, shared]:
            (root / "sessions").mkdir(parents=True)
            (root / "sessions" / "one.jsonl").write_text(content)
            (root / "history.jsonl").write_text(content)
        self.ok(b.call("run", "alice", "--", "--version"))
        self.assertTrue((local / "sessions").is_symlink())
        self.assertEqual((local / "sessions" / "one.jsonl").read_text(), content)
        self.assertEqual((shared / "history.jsonl").read_text(), content)


if __name__ == "__main__":
    unittest.main()
