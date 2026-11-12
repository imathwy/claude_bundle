"""Offline runtime integrity tests against functions in the current launcher.

Only the final CLI dispatch is removed. No ignored baseline implementation or
historical function fragments are loaded. All payloads are harmless fixtures.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
TEST_ROOT = REPO / ".work" / "tests-20261113"
RUNTIME = b'#!/bin/sh\nprintf "%s\\n" synthetic-runtime\n'


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


class RuntimeFunctionTests(unittest.TestCase):
    def setUp(self):
        TEST_ROOT.mkdir(parents=True, exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="runtime-case-", dir=TEST_ROOT)
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        for name in ["bin", "runtime/claude/versions", "tmp", "cache", "caller-home"]:
            (self.root / name).mkdir(parents=True)
        source = (REPO / "bin" / "claude-profile").read_text()
        dispatch = 'main "$@"\n'
        self.assertTrue(source.endswith(dispatch), "Update this fixture if CLI dispatch changes")
        self.script = self.root / "bin" / "claude-profile"
        self.script.write_text(source.removesuffix(dispatch) + '\n"$@"\n')
        self.script.chmod(0o700)
        self.runtime = self.root / "runtime" / "claude" / "versions" / "1.0.0"
        self.current = self.runtime.parent.parent / "current"
        self.current.symlink_to("versions/1.0.0")
        self.env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": str(self.root / "caller-home"),
            "TMPDIR": str(self.root / "tmp"), "TMP": str(self.root / "tmp"),
            "TEMP": str(self.root / "tmp"), "XDG_CACHE_HOME": str(self.root / "cache"),
            "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
        }

    def call(self, *args, env=None):
        return subprocess.run(
            [str(self.script), *map(str, args)], cwd=self.root,
            env={**self.env, **(env or {})}, text=True, capture_output=True, timeout=15,
        )

    def sidecar(self, value=None):
        path = Path(str(self.runtime) + ".sha256")
        path.write_text(f"{value or digest(RUNTIME)}  {self.runtime.name}\n")
        return path

    def binary(self):
        self.runtime.write_bytes(RUNTIME)
        self.runtime.chmod(0o700)
        self.sidecar()

    def parts(self):
        path = Path(str(self.runtime) + ".parts")
        path.mkdir()
        chunks = [RUNTIME[:10], RUNTIME[10:]]
        manifest = []
        for number, payload in enumerate(chunks):
            name = f"part-{number:02d}"
            (path / name).write_bytes(payload)
            manifest.append(f"{digest(payload)}  {name}\n")
        (path / "MANIFEST.sha256").write_text("".join(manifest))
        self.sidecar()
        return path

    def rejected(self, result):
        self.assertNotEqual(result.returncode, 0, (result.stdout, result.stderr))
        self.assertFalse(list(self.runtime.parent.glob("*.tmp.*")))

    def resolved(self, result, expected=None):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), str(expected or self.runtime))

    def test_verified_existing_binary(self):
        self.binary()
        self.resolved(self.call("resolve_launcher"))

    def test_existing_hash_mismatch(self):
        self.binary()
        self.runtime.write_bytes(b"bad")
        self.rejected(self.call("resolve_launcher"))

    def test_existing_missing_hash(self):
        self.binary()
        Path(str(self.runtime) + ".sha256").unlink()
        self.rejected(self.call("resolve_launcher"))

    def test_reassembly(self):
        self.parts()
        self.resolved(self.call("resolve_launcher"))
        self.assertEqual(self.runtime.read_bytes(), RUNTIME)
        self.assertTrue(os.access(self.runtime, os.X_OK))

    def test_part_hash_failure_propagates_inside_conditional_substitution(self):
        parts = self.parts()
        (parts / "part-00").write_bytes(b"bad")
        result = subprocess.run(
            ["bash", "-c",
             'source "$1" true; if value="$(resolve_launcher)"; then exit 0; else exit 17; fi',
             "fixture", str(self.script)], cwd=self.root, env=self.env,
            text=True, capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 17, result.stderr)
        self.assertFalse(self.runtime.exists())
        self.assertFalse(list(self.runtime.parent.glob("*.tmp.*")))

    def test_extra_part_rejected(self):
        parts = self.parts()
        (parts / "part-02").write_bytes(b"extra")
        self.rejected(self.call("resolve_launcher"))
        self.assertFalse(self.runtime.exists())

    def test_missing_part_rejected(self):
        parts = self.parts()
        (parts / "part-01").unlink()
        self.rejected(self.call("resolve_launcher"))
        self.assertFalse(self.runtime.exists())

    def test_duplicate_manifest_entry_rejected(self):
        parts = self.parts()
        manifest = parts / "MANIFEST.sha256"
        manifest.write_text(manifest.read_text() * 2)
        self.rejected(self.call("resolve_launcher"))
        self.assertFalse(self.runtime.exists())

    def test_missing_manifest_rejected(self):
        parts = self.parts()
        (parts / "MANIFEST.sha256").unlink()
        self.rejected(self.call("resolve_launcher"))
        self.assertFalse(self.runtime.exists())

    def test_part_symlink_rejected(self):
        parts = self.parts()
        part = parts / "part-00"
        outside = self.root / "payload"
        outside.write_bytes(part.read_bytes())
        part.unlink()
        part.symlink_to(outside)
        self.rejected(self.call("resolve_launcher"))
        self.assertFalse(self.runtime.exists())

    def test_bad_final_hash_removes_temporary_runtime(self):
        self.parts()
        self.sidecar("0" * 64)
        self.rejected(self.call("resolve_launcher"))
        self.assertFalse(self.runtime.exists())

    def test_escaping_current_does_not_write_external_path(self):
        self.parts()
        self.current.unlink()
        outside = self.root / "outside"
        self.current.symlink_to(outside)
        self.rejected(self.call("resolve_launcher"))
        self.assertFalse(outside.exists())

    def test_parts_directory_escape(self):
        parts = self.parts()
        outside = self.root / "outside-parts"
        parts.rename(outside)
        parts.symlink_to(outside)
        self.rejected(self.call("resolve_launcher"))
        self.assertFalse(self.runtime.exists())

    def test_hash_sidecar_symlink_rejected(self):
        self.binary()
        sidecar = Path(str(self.runtime) + ".sha256")
        outside = self.root / "hash"
        sidecar.rename(outside)
        sidecar.symlink_to(outside)
        self.rejected(self.call("resolve_launcher"))

    def test_eight_concurrent_reassemblies_publish_identical_verified_runtime(self):
        self.parts()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.call("resolve_launcher"), range(8)))
        for result in results:
            self.resolved(result)
        self.assertEqual(self.runtime.read_bytes(), RUNTIME)
        self.assertFalse(list(self.runtime.parent.glob("*.tmp.*")))

    def test_explicit_external_runtime_does_not_require_bundled_runtime(self):
        external = self.root / "approved-runtime"
        external.write_bytes(RUNTIME)
        external.chmod(0o700)
        env = {"CLAUDE_REAL_BIN": str(external), "CLAUDE_ALLOW_EXTERNAL_RUNTIME": "1"}
        self.resolved(self.call("resolve_launcher", env=env), external)
        profile = self.root / "profiles" / "synthetic"
        profile.mkdir(parents=True)
        result = self.call("ensure_profile_launcher", profile, env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((profile / ".local" / "bin" / "claude").resolve(), external)

    def test_unapproved_external_runtime_rejected(self):
        external = self.root / "external"
        external.write_bytes(RUNTIME)
        external.chmod(0o700)
        self.rejected(self.call("resolve_launcher", env={"CLAUDE_REAL_BIN": str(external)}))

    def test_explicit_external_runtime_with_bad_recorded_hash_rejected(self):
        external = self.root / "external"
        external.write_bytes(RUNTIME)
        external.chmod(0o700)
        Path(str(external) + ".sha256").write_text("0" * 64 + "  external\n")
        self.rejected(self.call("resolve_launcher", env={
            "CLAUDE_REAL_BIN": str(external), "CLAUDE_ALLOW_EXTERNAL_RUNTIME": "1",
        }))

    def test_missing_current_fallback_ignores_unrecorded_temporary_executable(self):
        self.binary()
        self.current.unlink()
        temporary = self.runtime.with_name("99.0.tmp.321")
        temporary.write_bytes(b"not a runtime")
        temporary.chmod(0o700)
        self.resolved(self.call("resolve_launcher"))

    def test_missing_current_fallback_from_recorded_parts(self):
        self.parts()
        self.current.unlink()
        self.resolved(self.call("resolve_launcher"))
        self.assertEqual(self.runtime.read_bytes(), RUNTIME)


if __name__ == "__main__":
    unittest.main(verbosity=2)
