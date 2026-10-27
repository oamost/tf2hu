import csv
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from mapping import rvc_dataset, train_manifest


class DatasetTests(unittest.TestCase):
    def test_speech_probes_filter_metadata_and_require_disjoint_groups(self):
        def m(path, group, role="train", speaker="pyro", seconds="3"):
            return {"speaker": speaker, "path": path, "group": group,
                    "role": role, "seconds": seconds}
        def c(path, english="This is a complete spoken sentence.", seconds=3,
              speaker="pyro", verdict="translate"):
            return {"id": path, "english": english, "seconds": seconds,
                    "speaker": speaker, "verdict": verdict}
        manifest = [m("a.mp3", "g1"), m("b.mp3", "g2"), m("c.mp3", "g3"),
                    m("d.mp3", "g4", "holdout"), m("e.mp3", "g5", "holdout"),
                    m("short.mp3", "g6"), m("mvm/x.mp3", "g7"),
                    m("sf12_bcon/a.mp3", "g8", speaker="merasmus")]
        catalogue = [c("a.mp3"), c("b.mp3"), c("c.mp3"), c("d.mp3"), c("e.mp3"),
                     c("short.mp3", "No!"), c("mvm/x.mp3"), c("sf12_bcon/a.mp3")]
        result = rvc_dataset.build_speech_probes(manifest, catalogue, "pyro")
        self.assertEqual(result["status"], "READY")
        self.assertEqual([x["path"] for x in result["clips"]],
                         ["a.mp3", "b.mp3", "c.mp3", "d.mp3", "e.mp3"])
        self.assertEqual([x["role"] for x in result["clips"]],
                         ["train"] * 3 + ["holdout"] * 2)
        self.assertEqual(len({x["group"] for x in result["clips"]}), 5)

    def test_speech_probes_block_insufficient_evidence(self):
        m = {"speaker": "pyro", "path": "a.mp3", "group": "g1",
             "role": "train", "seconds": "3"}
        c = {"id": "a.mp3", "english": "This is a full spoken sentence.",
             "seconds": 3, "speaker": "pyro", "verdict": "translate"}
        result = rvc_dataset.build_speech_probes([m], [c], "pyro")
        self.assertEqual(result["status"], "BLOCKED")
        self.assertTrue(result["reason"])

    def test_speech_probes_require_words_and_distinct_groups_not_descriptions(self):
        manifest = []
        catalogue = []
        for path, role, group, seconds, english, verdict in (
            ("punctuation.mp3", "train", "bad-punctuation", 3, "... !!! ??? ;;;", "translate"),
            ("description.mp3", "train", "bad-description", 3, "(laughing loudly and maniacally)", "translate"),
            ("too-short.mp3", "train", "bad-short", 1.49, "This is a complete sentence.", "translate"),
            ("too-long.mp3", "train", "bad-long", 8.01, "This is a complete sentence.", "translate"),
            ("dropped.mp3", "train", "bad-drop", 3, "This is a complete sentence.", "drop"),
            ("halloween_merasmus/sf12_bcon_test.mp3", "train", "bombinomicon", 3,
             "This is a complete sentence.", "translate"),
            ("a.mp3", "train", "one", 1.5, "This is a complete sentence.", "translate"),
            ("aa.mp3", "train", "one", 3, "This is another complete sentence.", "translate"),
            ("b.mp3", "train", "two", 8, "This is a complete sentence.", "translate"),
            ("c.mp3", "train", "three", 3, "This is a complete sentence.", "translate"),
            ("d.mp3", "holdout", "one", 3, "This is a complete sentence.", "translate"),
            ("e.mp3", "holdout", "four", 3, "This is a complete sentence.", "translate"),
            ("f.mp3", "holdout", "five", 3, "This is a complete sentence.", "translate"),
        ):
            manifest.append({"path": path, "speaker": "merasmus", "role": role,
                             "group": group, "seconds": str(seconds)})
            catalogue.append({"id": path, "english": english, "verdict": verdict})
        result = rvc_dataset.build_speech_probes(manifest, catalogue, "merasmus")
        self.assertEqual(result["status"], "READY")
        self.assertEqual(result["eligible_train"], 4)
        self.assertEqual(result["eligible_holdout"], 3)
        self.assertEqual([row["path"] for row in result["clips"]],
                         ["a.mp3", "b.mp3", "c.mp3", "e.mp3", "f.mp3"])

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

    def test_stage_rejects_contaminated_manifest_rows_and_reports_reasons(self):
        import shutil
        rows = [("alpha", "mvm/norm/robot.wav", 0.5, "robot", "train", ""),
                ("merasmus", "halloween_merasmus/sf12_bcon_test.wav", 0.5,
                 "foreign", "holdout", "")]
        with self.manifest.open("a", newline="") as handle:
            csv.writer(handle, delimiter="\t").writerows(rows)
        for _, path, *_ in rows:
            destination = self.source / path
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(self.source / "a/b.wav", destination)
        result = self.stage()
        self.assertEqual({row["path"] for row in result["rows"]}, {"a/b.wav", "a/c.wav"})
        self.assertEqual(result["counts"], {"alpha": {"train": 1, "holdout": 1}})
        self.assertEqual(result["issues"], [
            "alpha/mvm/norm/robot.wav: skipped: robot-processed MvM variant; identity training uses clean voice",
            "merasmus/halloween_merasmus/sf12_bcon_test.wav: skipped: voice owned by bombinomicon",
        ])
        self.assertEqual(len(list((self.output / "dataset").rglob("*.wav"))), 2)

    def test_stage_reports_all_contaminated_rows_without_staging_audio(self):
        with self.manifest.open("w", newline="") as handle:
            writer = csv.writer(handle, delimiter="\t")
            writer.writerow(train_manifest.COLUMNS)
            writer.writerow(("alpha", "mvm/mght/robot.wav", 0.5, "robot", "train", ""))
        result = self.stage()
        self.assertEqual(result["rows"], [])
        self.assertEqual(result["counts"], {})
        self.assertEqual(result["issues"], [
            "alpha/mvm/mght/robot.wav: skipped: robot-processed MvM variant; identity training uses clean voice",
        ])
        self.assertFalse(list(self.output.rglob("*.wav")))

    def test_identity_exclusion_predicate_is_shared_with_manifest(self):
        self.assertIs(rvc_dataset.identity_exclusion_reason,
                      train_manifest.identity_exclusion_reason)
        for path, speaker, reason in (
            ("mvm/norm/medic.mp3", "medic",
             "robot-processed MvM variant; identity training uses clean voice"),
            ("halloween_merasmus/sf12_bcon_test.mp3", "merasmus", "voice owned by bombinomicon"),
            ("halloween_merasmus/sf12_bcon_test.mp3", "bombinomicon", ""),
            ("medic_mvm_spoken.mp3", "medic", ""),
        ):
            self.assertEqual(train_manifest.identity_exclusion_reason(path, speaker), reason)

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
        with (self.output / "index.tsv").open(newline="") as handle:
            index = list(csv.DictReader(handle, delimiter="\t"))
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
