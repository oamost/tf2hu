import csv
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from mapping import rvc_dataset


class DatasetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(dir="thirdparty/tmp"))
        self.source = self.tmp / "source"
        self.source.mkdir()
        self.manifest = self.tmp / "manifest.tsv"
        self.output = self.tmp / "out"
        rows = [("alpha", "a/b.wav", 0.5, "g1", "train", ""),
                ("alpha", "a/c.wav", 0.5, "g2", "holdout", ""),
                ("alpha", "a/d.wav", 0.5, "g3", "excluded", "")]
        with self.manifest.open("w", newline="") as f:
            w = csv.writer(f, delimiter="\t"); w.writerow(("speaker", "path", "seconds", "group", "role", "reason")); w.writerows(rows)
        for _, name, *_ in rows:
            (self.source / name).parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=0.5", "-y", str(self.source / name)], check=True)

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp)

    def stage(self, force=False, rate=32000):
        return rvc_dataset.stage(self.manifest, self.source, self.output, rate, force=force)

    def test_sanitisation_and_role_split_resume_force_determinism(self):
        self.assertEqual(rvc_dataset.sanitize("a/b c.wav"), "a_b_c.wav")
        result = self.stage()
        self.assertEqual(result["counts"]["alpha"], {"train": 1, "holdout": 1})
        self.assertFalse(list((self.output / "dataset").rglob("*d.wav")))
        wav = self.output / "dataset/alpha/train/a_b.wav"
        before = wav.stat().st_mtime_ns
        index = (self.output / "index.tsv").read_bytes()
        self.stage(); self.assertEqual(wav.stat().st_mtime_ns, before)
        self.stage(force=True); self.assertEqual((self.output / "index.tsv").read_bytes(), index)

    def test_validate_rate_duration_and_changed_source(self):
        self.stage()
        wav = self.output / "dataset/alpha/train/a_b.wav"
        self.assertEqual(rvc_dataset.validate_wav(wav, 32000, 0.5), [])
        self.assertTrue(rvc_dataset.validate_wav(wav, 48000, 0.5))
        with (self.source / "a/b.wav").open("ab") as f: f.write(b"changed")
        self.stage(); self.assertEqual(rvc_dataset.validate_wav(wav, 32000, 0.5), [])

    def test_same_stem_with_two_suffixes_keeps_both_clips(self):
        rows = [("alpha", "s/hit.mp3", 0.5, "g4", "train", ""),
                ("alpha", "s/hit.wav", 0.7, "g5", "train", "")]
        with self.manifest.open("a", newline="") as f:
            w = csv.writer(f, delimiter="\t"); w.writerows(rows)
        for _, name, seconds, *_ in rows:
            (self.source / name).parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                            f"sine=frequency=440:duration={seconds}", "-y",
                            str(self.source / name)], check=True)
        self.stage()
        index = list(csv.DictReader((self.output / "index.tsv").open(newline=""),
                                    delimiter="\t"))
        paths = [row["wav_path"] for row in index]
        self.assertEqual(len(paths), len(set(paths)))
        self.assertEqual(len([p for p in paths if p.endswith("s_hit_mp3.wav")]), 1)
        self.assertEqual(len([p for p in paths if p.endswith("s_hit_wav.wav")]), 1)
        files = sorted(p.name for p in (self.output / "dataset/alpha/train").glob("s_hit*.wav"))
        self.assertEqual(files, ["s_hit_mp3.wav", "s_hit_wav.wav"])
        self.assertEqual(rvc_dataset.output_stem(rows[0] and dict(zip(
            ("speaker", "path", "seconds", "group", "role", "reason"), rows[0])),
            rvc_dataset.stem_collisions([dict(zip(
                ("speaker", "path", "seconds", "group", "role", "reason"), r)) for r in rows])),
            "s_hit_mp3")


if __name__ == "__main__": unittest.main()
