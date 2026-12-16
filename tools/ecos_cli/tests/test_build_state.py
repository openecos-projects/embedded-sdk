"""Host-only checks for incremental build decisions and dependency validation."""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecos_cli import build_state  # noqa: E402
from ecos_cli.build_contract import BuildLayout  # noqa: E402


class BuildStateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.layout = BuildLayout(base / "Project with spaces")
        self.layout.build_dir.mkdir(parents=True)
        self.context = mock.Mock(root=base / "sdk", user_bsp_root=base / "bsp")
        self.context.root.mkdir()
        self.header = self.layout.root / "private file.value"
        self.header.write_bytes(b"first")
        self.digest = hashlib.sha256(b"first").hexdigest()
        self.state = {"dependencies": {"project:private file.value": self.digest}}

    def test_dependency_changes_and_out_of_scope_paths(self):
        verify = build_state.verify_dependencies
        verify(self.layout, self.context, self.state)
        self.header.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "stale build input"):
            verify(self.layout, self.context, self.state)
        self.header.write_bytes(b"first")
        outside = self.layout.root.parent / "outside"
        outside.write_bytes(b"first")
        for key in ("bogus:private file.value", "project:../outside", f"project:{outside}"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "invalid build input"):
                verify(self.layout, self.context, {"dependencies": {key: self.digest}})

    def test_dependency_queries_record_transitive_files_and_fail_closed(self):
        cmake = self.context.root / "shared file.cmake"
        cmake.write_bytes(b"first")
        # Absolute Windows paths contain a colon. Neither spaces nor additional
        # colons in the drive-qualified filename delimit a Ninja dependency.
        deps = f"object: #deps 1\n    {self.header.as_posix()}\n\n".encode()
        query = f"build.ninja:\n  input: RERUN_CMAKE\n    | {cmake.as_posix()}\n".encode()
        args = (self.layout, self.context, "ninja", {"inputs": []}, {})
        with mock.patch.object(build_state.subprocess, "run", side_effect=[
            subprocess.CompletedProcess([], 0, stdout=deps),
            subprocess.CompletedProcess([], 0, stdout=query),
        ]):
            captured = build_state._dependencies(*args)
        self.assertEqual(captured, {
            "project:private file.value": self.digest, "sdk:shared file.cmake": self.digest,
        })
        failed = subprocess.CompletedProcess([], 1, stderr=b"query error")
        with mock.patch.object(build_state.subprocess, "run", return_value=failed):
            with self.assertRaisesRegex(ValueError, "query error"):
                build_state._dependencies(*args)

    def test_compiler_or_input_change_must_not_reuse_native_state(self):
        inputs = [{"identity": "project:main.c", "path": str(self.header), "sha256": self.digest}]
        resolved = {"source_fingerprint": "new", "inputs": inputs}
        previous = {"source_fingerprint": "old", "native_build": {**self.state, "graph": "same"}}
        args = (self.layout, self.context, resolved, [], "ninja", Path("cc"), {}, previous)
        with mock.patch.object(build_state, "_graph", return_value="same"):
            with self.assertRaisesRegex(ValueError, "did not rebuild"):
                build_state.capture(*args)
        with mock.patch.object(build_state, "_graph", return_value="new"), mock.patch.object(
            build_state, "_dependencies", return_value={}
        ):
            self.header.write_bytes(b"changed while compiling")
            with self.assertRaisesRegex(ValueError, "changed during build"):
                build_state.capture(*args)

    def test_selective_incremental_build_requires_verified_graph_and_newer_source(self):
        source = self.layout.root / "main.c"
        source.write_bytes(b"new")
        self.layout.artifact_manifest.touch()
        stamp = self.layout.artifact_manifest.stat().st_mtime_ns
        inputs = [{"identity": "project:main.c", "path": str(source), "sha256": "new"}]
        state = {"graph": "old", "inputs": {"project:main.c": "old"}}
        previous = {"native_build": state}
        args = (self.layout, {"inputs": inputs}, [], "ninja", Path("cc"), previous)
        with mock.patch.object(build_state, "_graph", return_value="old") as graph:
            os.utime(source, ns=(stamp, stamp))
            self.assertTrue(build_state.plan(*args).clean_first)
            os.utime(source, ns=(stamp, stamp + 2_000_000_000))
            self.assertFalse(build_state.plan(*args).clean_first)
            graph.return_value = "changed"
            self.assertTrue(build_state.plan(*args).clean_first)
        self.assertTrue(build_state.plan(*args[:-1], None).clean_first)
