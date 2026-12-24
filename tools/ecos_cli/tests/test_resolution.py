import os
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock


sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from ecos_cli import component_graph, project, project_model  # noqa: E402
from ecos_cli.sdk_resolver import SdkResolver  # noqa: E402
from test_project import create_sdk  # noqa: E402


class ResolutionTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.sdk = create_sdk(self.root / "sdk")
        with mock.patch.dict(os.environ, {"ECOS_USER_BSP_ROOT": str(self.root / "bsp")}):
            self.context = SdkResolver().resolve(explicit=str(self.sdk))
        self.board = self.sdk / "boards/StarrySkyL4/ecos-board.yml"
        self.target = self.sdk / "components/soc/ysyx-2512/ecos-soc.yml"

    def test_selection_and_model_share_yaml_only_within_each_operation(self):
        expected = Counter([*self.context.board_manifests(), self.target])
        read_text = Path.read_text
        reads = Counter()

        def read(path, *args, **kwargs):
            if path.name in ("ecos-board.yml", "ecos-soc.yml"):
                reads[path] += 1
            return read_text(path, *args, **kwargs)

        with mock.patch.object(Path, "read_text", read):
            for dry_run in (True, False):
                reads.clear()
                result = project.create_project(
                    self.context, "hello", parent=self.root, board="l4", dry_run=dry_run
                )
                self.assertEqual(reads, expected)
            reads.clear()
            project.set_board(self.context, "l4", project_root=Path(result["path"]))
            self.assertEqual(reads, expected)
            reads.clear()
            project_model.describe_board(self.context, "l4")
            self.assertEqual(reads, expected)

    def test_legacy_alias_collision_is_local_to_the_requested_name(self):
        legacy = self.sdk / "boards/Legacy/ecos-board.yml"
        legacy.parent.mkdir()
        legacy.write_text("schema: 1\nid: old\naliases: [l4]\n", encoding="utf-8")
        with self.assertRaisesRegex(project.BoardManifestError, "ambiguous"):
            project_model.describe_board(self.context, "l4")
        board = project_model.describe_board(self.context, "starrysky-l4")
        self.assertEqual(board["target"], "ysyx-2512")

    def test_explicit_board_index_keeps_the_public_selection_contract(self):
        index = project.board_index(self.context.board_manifests())
        self.assertEqual(index["l4"], [("starrysky-l4", "ysyx-2512")])
        self.assertEqual(
            project.resolve_board(self.context, "l4", index=index),
            project.resolve_board(self.context, "l4"),
        )

    def test_target_identity_errors_precede_schema_checks_and_refresh(self):
        for body, error in (
            ("schema: 1\nid: wrong\n", project.TargetNotFound),
            ("schema: 1\nid: ysyx-2512\n", project_model.ManifestValidationError),
        ):
            with self.subTest(body=body):
                self.target.write_text(body, encoding="utf-8")
                with self.assertRaises(error):
                    project_model.describe_board(self.context, "l4")

    def test_callback_changes_are_rechecked_before_metadata_is_written(self):
        result = project.create_project(
            self.context, "hello", parent=self.root, target="ysyx-l3"
        )
        metadata = Path(result["metadata"])
        before = metadata.read_bytes()

        def remap(_):
            text = self.board.read_text(encoding="utf-8")
            self.board.write_text(text.replace("ysyx-2512", "ysyx-l3"), encoding="utf-8")

        with self.assertRaisesRegex(project_model.CapabilityMismatchError, "maps to"):
            project.set_board(
                self.context, "l4", project_root=Path(result["path"]), validator=remap
            )
        self.assertEqual(metadata.read_bytes(), before)

    def component(self, name, **fields):
        path = self.sdk / "components" / name / "ecos-component.yml"
        path.parent.mkdir()
        path.write_text(f"schema: 1\nid: {name}\n", encoding="utf-8")
        return [(path, {"schema": 1, "id": name, **fields})]

    def test_file_error_is_reported_before_a_later_missing_dependency(self):
        candidates = {
            "app": self.component("app", dependencies=["first", "missing"]),
            "first": self.component("first", sources=["first.c"]),
        }

        def resolve():
            return project_model._resolve_components(
                self.context, ["app"], project_model._Inputs(self.root, self.sdk),
                get_candidates=lambda: candidates,
            )

        with self.assertRaisesRegex(project_model.ManifestValidationError, "first.c"):
            resolve()
        (self.sdk / "components/first/first.c").touch()
        with self.assertRaisesRegex(project_model.ComponentResolutionError, "missing"):
            resolve()

    def test_same_candidates_recheck_nested_headers_on_every_graph(self):
        candidates = {"demo": self.component("demo", include_dirs=["include"])}
        header = self.sdk / "components/demo/include/sub/demo.h"
        header.parent.mkdir(parents=True)

        def resolve():
            inputs = project_model._Inputs(self.root, self.sdk)
            model = project_model._resolve_components(
                self.context, ["demo"], inputs, get_candidates=lambda: candidates
            )
            return model, inputs.fingerprint()

        header.write_bytes(b"/* one */")
        first, before = resolve()
        header.write_bytes(b"/* two */")
        second, after = resolve()
        self.assertEqual(first, second)
        self.assertNotEqual(before, after)


class ComponentGraphTest(unittest.TestCase):
    def test_graph_needs_no_files_and_visits_shared_dependencies_once(self):
        values = {
            "app": {"dependencies": ["api"], "private_dependencies": ["driver"]},
            "api": {"dependencies": ["common"]},
            "driver": {"private_dependencies": ["common"]},
            "common": {"sources": ["not-on-disk.c"]},
        }
        candidates = {
            name: [(Path(name) / "ecos-component.yml", {"schema": 1, "id": name, **fields})]
            for name, fields in values.items()
        }
        order = list(component_graph.iter_components(candidates, ["app", "api"]))
        self.assertEqual([item.id for item in order], ["common", "api", "driver", "app"])
        candidates["common"][0][1]["dependencies"] = ["app"]
        with self.assertRaisesRegex(
            project_model.ComponentResolutionError, "app -> api -> common -> app"
        ):
            list(component_graph.iter_components(candidates, ["app"]))


if __name__ == "__main__":
    unittest.main()
