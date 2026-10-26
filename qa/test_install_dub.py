from __future__ import annotations

import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from mapping import path_map
from run import install_dub


ROOT = Path(__file__).resolve().parents[1]
STAGING = ROOT / "bin/staging"


class InstallDubTests(unittest.TestCase):
    def setUp(self) -> None:
        STAGING.mkdir(parents=True, exist_ok=True)
        self.sandbox = Path(tempfile.mkdtemp(prefix="install_dub_test_", dir=STAGING))
        self.game = self.sandbox / "game"
        (self.game / "tf").mkdir(parents=True)
        (self.game / "tf/tf2_sound_vo_english_dir.vpk").write_bytes(b"stock-vpk-fixture")
        self.output = self.sandbox / "output"
        self.output.mkdir()
        self.entries = []
        for index, verdict in enumerate(("drop", "translate", "translate")):
            relative = f"sound/vo/test{index}.mp3"
            output_path = self.output / relative
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_bytes(f"dub-{index}".encode())
            self.entries.append(SimpleNamespace(
                output_path=output_path,
                sound_rel_path=relative,
                verdict=verdict,
            ))

    def tearDown(self) -> None:
        shutil.rmtree(self.sandbox, ignore_errors=True)

    def mapped(self):
        return patch.object(path_map, "build_path_map", return_value=self.entries)

    def test_rejects_game_without_stock_voice_vpk(self) -> None:
        invalid = self.sandbox / "invalid"
        (invalid / "tf").mkdir(parents=True)
        with self.assertRaisesRegex(FileNotFoundError, "tf2_sound_vo_english_dir.vpk"):
            install_dub.validate_game_root(invalid)

    def test_installs_files_manifest_and_verifies(self) -> None:
        with self.mapped():
            result = install_dub.install_overlay(output_root=self.output, game_root=self.game)
            overlay = self.game / "tf/custom/tf2hu_dub"
            self.assertFalse(result["problems"])
            self.assertEqual(result["coverage"]["dropped_nonverbal"], 1)
            self.assertEqual(result["coverage"]["carry_available"], 0)
            self.assertEqual(result["coverage"]["available"], 2)
            for entry in self.entries[1:]:
                self.assertEqual((overlay / entry.sound_rel_path).read_bytes(), entry.output_path.read_bytes())
            self.assertFalse((overlay / self.entries[0].sound_rel_path).exists())
            manifest = overlay / "tf2hu_manifest.tsv"
            rows = manifest.read_text(encoding="utf-8").splitlines()
            self.assertEqual(rows[0], "overlay_rel_path\tbytes\tsha256")
            self.assertEqual(len(rows), len(self.entries))
            self.assertEqual(install_dub.verify_installation(
                output_root=self.output, game_root=self.game)["problems"], [])

    def test_reinstall_is_idempotent_removes_orphans_and_preserves_stock(self) -> None:
        vpk = self.game / "tf/tf2_sound_vo_english_dir.vpk"
        before = hashlib.sha256(vpk.read_bytes()).digest()
        with self.mapped():
            install_dub.install_overlay(output_root=self.output, game_root=self.game)
            orphan = self.game / "tf/custom/tf2hu_dub/sound/vo/orphan.mp3"
            orphan.parent.mkdir(parents=True, exist_ok=True)
            orphan.write_bytes(b"orphan")
            dropped = self.game / "tf/custom/tf2hu_dub" / self.entries[0].sound_rel_path
            dropped.write_bytes(b"old carried file")
            result = install_dub.install_overlay(output_root=self.output, game_root=self.game)
        self.assertEqual(result["emit"]["wrote"], 0)
        self.assertEqual(result["emit"]["kept"], 2)
        self.assertEqual(result["orphans_removed"], 2)
        self.assertFalse(orphan.exists())
        self.assertFalse(dropped.exists())
        self.assertEqual(hashlib.sha256(vpk.read_bytes()).digest(), before)

    def test_require_complete_refuses_partial_output(self) -> None:
        self.entries[-1].output_path.unlink()
        with self.mapped(), self.assertRaisesRegex(FileNotFoundError, "1 of 11933"):
            install_dub.collect_install_items(output_root=self.output, require_complete=True)

    def test_require_complete_rejects_symlinked_output(self) -> None:
        link = self.entries[-1].output_path
        target = self.sandbox / "outside.mp3"
        target.write_bytes(b"external")
        link.unlink()
        link.symlink_to(target)
        with self.mapped(), self.assertRaisesRegex(FileNotFoundError, "1 of 11933"):
            install_dub.collect_install_items(output_root=self.output, require_complete=True)

    def test_rejects_unsafe_mapped_overlay_path(self) -> None:
        self.entries[1].sound_rel_path = "../../outside.mp3"
        with self.mapped(), self.assertRaisesRegex(ValueError, "unsafe overlay path"):
            install_dub.collect_install_items(output_root=self.output)

    def test_install_rejects_symlinked_overlay_parent_before_any_write(self) -> None:
        outside = self.sandbox / "external"
        outside.mkdir()
        victim = outside / "target.mp3"
        overlay = self.game / "tf/custom/tf2hu_dub"
        (overlay / "sound/vo").mkdir(parents=True)
        (overlay / "sound/vo/test1.mp3").write_bytes(b"original")
        (overlay / "sound/vo/test2.mp3").unlink(missing_ok=True)
        (overlay / "sound/vo/test2.mp3").symlink_to(outside, target_is_directory=True)
        self.entries[2].sound_rel_path = "sound/vo/test2.mp3/target.mp3"
        self.entries[2].output_path.write_bytes(b"new payload")
        with self.mapped(), self.assertRaises((ValueError, OSError)):
            install_dub.install_overlay(output_root=self.output, game_root=self.game)
        self.assertFalse(victim.exists())
        self.assertEqual((overlay / "sound/vo/test1.mp3").read_bytes(), b"original")

    def test_rejects_unknown_mapping_verdict(self) -> None:
        self.entries[1].verdict = "pending"
        with self.mapped(), self.assertRaisesRegex(ValueError, "unknown mapping verdict"):
            install_dub.collect_install_items(output_root=self.output)

    def test_uninstall_is_idempotent_and_preserves_stock_vpk(self) -> None:
        with self.mapped():
            install_dub.install_overlay(output_root=self.output, game_root=self.game)
        first = install_dub.uninstall_overlay(game_root=self.game)
        second = install_dub.uninstall_overlay(game_root=self.game)
        self.assertTrue(first["restored"])
        self.assertGreater(first["removed_files"], 0)
        self.assertEqual(second["removed_files"], 0)
        self.assertTrue(first["stock_vpks_intact"])
        self.assertTrue(second["stock_vpks_intact"])

    def test_dry_run_reports_dropped_output_without_game_writes(self) -> None:
        target = self.game / "tf/custom/tf2hu_dub"
        with patch.object(install_dub, "DEFAULT_GAME_ROOT", self.game):
            result = install_dub.install_overlay(dry_run=True)
        self.assertEqual(result["coverage"]["total_expected"], 11933)
        self.assertEqual(result["coverage"]["carry_available"], 0)
        self.assertEqual(result["coverage"]["dropped_nonverbal"], 795)
        self.assertLessEqual(result["coverage"]["available"], 11933)
        self.assertTrue(result["dry_run"])
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
