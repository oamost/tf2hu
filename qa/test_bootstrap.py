from __future__ import annotations

import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from run import bootstrap

ROOT = Path(__file__).resolve().parents[1]


class Response:
    def __init__(self, data: bytes, status: int):
        self.data = data
        self.status = status

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            size = len(self.data)
        data, self.data = self.data[:size], self.data[size:]
        return data

    def getcode(self) -> int:
        return self.status

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class BootstrapTests(unittest.TestCase):
    def temporary_directory(self):
        return tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")

    def test_real_declared_artifacts_are_valid(self):
        result = bootstrap.verify_artifacts()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["problems"], [])

    def test_artifact_paths_are_confined_to_thirdparty(self):
        for rel_path in ("../outside.bin", "bin/foo"):
            artifact = bootstrap.DeclaredArtifact("escape", rel_path)
            with self.subTest(rel_path=rel_path):
                with self.assertRaises(ValueError):
                    bootstrap.verify_artifacts((artifact,))
                with self.temporary_directory() as temporary:
                    with self.assertRaises(ValueError):
                        bootstrap.download_artifact(artifact, root=temporary)

    def test_offline_download_refuses_missing_and_accepts_valid_file(self):
        data = b"already present"
        artifact = bootstrap.DeclaredArtifact(
            "offline", "thirdparty/test/offline.bin", len(data), hashlib.sha256(data).hexdigest())
        with self.temporary_directory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(RuntimeError, "offline mode"):
                bootstrap.download_artifact(artifact, root=root)
            target = root / artifact.rel_path
            target.parent.mkdir(parents=True)
            target.write_bytes(data)
            self.assertEqual(bootstrap.download_artifact(artifact, root=root), target)

    def test_download_resumes_part_and_verifies_before_atomic_install(self):
        data = b"verified resumable content"
        cut = 9
        artifact = bootstrap.DeclaredArtifact(
            "resumable", "thirdparty/test/file.bin", len(data), hashlib.sha256(data).hexdigest(),
            "https://example.invalid/file")
        with self.temporary_directory() as temporary:
            root = Path(temporary)
            target = root / artifact.rel_path
            target.parent.mkdir(parents=True)
            requests = []

            def opener(request):
                requests.append(request)
                if len(requests) == 1:
                    self.assertIsNone(request.get_header("Range"))
                    return Response(data[:cut], 200)
                self.assertEqual(request.get_header("Range"), f"bytes={cut}-")
                return Response(data[cut:], 206)

            with self.assertRaisesRegex(ValueError, "size mismatch"):
                bootstrap.download_artifact(artifact, root=root, offline=False, opener=opener)
            self.assertEqual(bootstrap.download_artifact(artifact, root=root, offline=False,
                                                          opener=opener), target)
            self.assertEqual(target.read_bytes(), data)
            self.assertFalse(target.with_name(target.name + ".part").exists())
            self.assertEqual(len(requests), 2)

    def test_download_restarts_if_range_ignored_and_rejects_corruption(self):
        expected = b"correct"
        artifact = bootstrap.DeclaredArtifact(
            "corrupt", "thirdparty/test/corrupt.bin", len(expected),
            hashlib.sha256(expected).hexdigest(), "https://example.invalid/file")
        with self.temporary_directory() as temporary:
            root = Path(temporary)
            target = root / artifact.rel_path
            target.parent.mkdir(parents=True)
            target.with_name(target.name + ".part").write_bytes(b"old")
            def opener(_request):
                return Response(b"badbytes", 200)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                bootstrap.download_artifact(artifact, root=root, offline=False, opener=opener)
            self.assertFalse(target.exists())

    def make_game(self, directory: Path) -> Path:
        game = directory / "steamapps/common/Team Fortress 2"
        tf = game / "tf"
        tf.mkdir(parents=True)
        (tf / "tf2_sound_vo_english_dir.vpk").write_bytes(b"vo")
        (tf / "tf2_misc_dir.vpk").write_bytes(b"misc")
        return game

    def test_discovery_parses_libraryfolders_and_validates_vpks(self):
        with self.temporary_directory() as temporary:
            root = Path(temporary)
            game = self.make_game(root / "library")
            vdf = root / "libraryfolders.vdf"
            vdf.write_text('"libraryfolders" { "0" { "path" "' +
                           str(root / "library").replace("\\", "\\\\") + '" } }', encoding="utf-8")
            found = bootstrap.discover_game_installation(vdf_paths=[vdf], candidate_roots=[])
            self.assertEqual(found["game_root"], str(game.resolve()))
            self.assertEqual(found["vpk_count"], 2)

    def test_discovery_missing_and_ambiguous_cases(self):
        with self.temporary_directory() as temporary:
            root = Path(temporary)
            with self.assertRaisesRegex(FileNotFoundError, "no valid Team Fortress 2"):
                bootstrap.discover_game_installation(vdf_paths=[], candidate_roots=[])
            game_a = self.make_game(root / "a")
            game_b = self.make_game(root / "b")
            with self.assertRaisesRegex(RuntimeError, "ambiguous"):
                bootstrap.discover_game_installation(vdf_paths=[], candidate_roots=[game_a, game_b])

    def test_discovers_real_host_installation(self):
        result = bootstrap.discover_game_installation()
        self.assertEqual(Path(result["game_root"]),
                         Path("/private/SteamLibrary/steamapps/common/Team Fortress 2").resolve())

    def test_qwen_mode_defaults_and_toggles(self):
        with self.temporary_directory() as temporary:
            state = Path(temporary) / "state"
            self.assertFalse(bootstrap.get_qwen_mode(state_dir=state)["enabled"])
            self.assertTrue(bootstrap.set_qwen_mode(True, reason="authorized", state_dir=state)["enabled"])
            self.assertTrue(bootstrap.get_qwen_mode(state_dir=state)["enabled"])
            self.assertFalse(bootstrap.set_qwen_mode(False, reason="off", state_dir=state)["enabled"])
            self.assertFalse(bootstrap.get_qwen_mode(state_dir=state)["enabled"])

    def test_shared_layout_check_read_only_and_mutating(self):
        self.assertTrue(bootstrap.check_shared_layout()["ok"])
        with self.temporary_directory() as temporary:
            root = Path(temporary) / "repo"
            store = Path(temporary) / "store"
            root.mkdir()
            for name in bootstrap.REQUIRED_FILES:
                (root / name).write_text("ok\n", encoding="utf-8")
            read_only = bootstrap.check_shared_layout(root=root, model_store=store, create=False)
            self.assertFalse(read_only["ok"])
            self.assertEqual(set(read_only["missing_dirs"]), set(bootstrap.REQUIRED_DIRS))
            mutated = bootstrap.check_shared_layout(root=root, model_store=store, create=True)
            self.assertTrue(mutated["ok"])


if __name__ == "__main__":
    unittest.main()
