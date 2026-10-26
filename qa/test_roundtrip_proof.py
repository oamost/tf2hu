import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from qa.roundtrip_proof import (
    ROOT,
    _default_sample,
    run_sandbox_roundtrip,
    verify_carried_output_roundtrip,
    verify_complete_inventory,
)


class RoundtripProofTests(unittest.TestCase):
    def test_complete_real_inventory(self):
        result = verify_complete_inventory()
        self.assertTrue(result["ok"], result["problems"][:10])
        self.assertEqual(result["audio_entries"], 12728)
        self.assertEqual(result["text_entries"], 46)
        self.assertEqual(result["talker_files"], 21)
        self.assertEqual(result["soundscript_files"], 21)
        self.assertEqual(result["resource_files"], 4)

    def test_stratified_original_audio_sample_roundtrips(self):
        result = run_sandbox_roundtrip()
        self.assertTrue(result["ok"], result["problems"][:10])
        self.assertGreater(result["tested_files"], 0)
        self.assertEqual(result["byte_identical"], result["tested_files"])
        paths = _default_sample(ROOT / "input/sound/vo")
        self.assertTrue(any(path.endswith(".mp3") for path in paths))
        self.assertTrue(any(path.endswith(".wav") for path in paths))
        for category in ("mvm/", "compmode/", "taunts/", "halloween_"):
            self.assertTrue(any(category in path for path in paths), category)

    def test_no_dropped_or_carried_output_roundtrips(self):
        result = verify_carried_output_roundtrip()
        self.assertTrue(result["ok"], result["problems"][:10])
        self.assertEqual(result["tested_files"], 0)
        self.assertEqual(result["byte_identical"], 0)
        self.assertEqual(result["carried"], 0)
        self.assertEqual(result["dropped"], 795)

    def test_existing_dropped_output_breaks_roundtrip_contract(self):
        from mapping.path_map import build_path_map
        entry = next(entry for entry in build_path_map() if entry.verdict == "drop")
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            output = Path(directory) / "output"
            dropped_path = output / entry.sound_rel_path
            dropped_path.parent.mkdir(parents=True)
            dropped_path.write_bytes(b"old carried audio")
            result = verify_carried_output_roundtrip(output_root=output)
            self.assertFalse(result["ok"])
            self.assertTrue(any(entry.rel_path in issue for issue in result["problems"]))

    def test_detects_corrupted_reextracted_byte(self):
        source = ROOT / "input/sound/vo"
        rel_path = next(path.relative_to(source).as_posix()
                        for path in source.rglob("*.mp3"))
        from pipeline import audio_mastering

        emit = audio_mastering.emit_overlay

        def corrupt(items, overlay_root):
            result = emit(items, overlay_root)
            target = Path(overlay_root) / "sound/vo" / rel_path
            data = bytearray(target.read_bytes())
            data[0] ^= 1
            target.write_bytes(data)
            return result

        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as staging:
            with patch("qa.roundtrip_proof.emit_overlay", side_effect=corrupt):
                result = run_sandbox_roundtrip(
                    source_root=ROOT / "input", rel_paths=[rel_path], staging_dir=staging)
        self.assertFalse(result["ok"])
        self.assertEqual(result["mismatched"], 1)
        self.assertEqual(result["byte_identical"], 0)


if __name__ == "__main__":
    unittest.main()
