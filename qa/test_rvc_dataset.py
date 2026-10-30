import csv
import hashlib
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

    def stage(self, force=False, rate=32000, **kwargs):
        return rvc_dataset.stage(self.manifest, self.source, self.output, rate,
                                 force=force, **kwargs)

    def add_source(self, rel, seconds=0.5):
        path = self.source / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                        f"sine=frequency=440:duration={seconds}", "-y",
                        str(path)], check=True)
        return path

    def append_rows(self, rows):
        with self.manifest.open("a", newline="") as handle:
            csv.writer(handle, delimiter="\t").writerows(rows)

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

    def test_manifest_binds_source_identity_to_slice_and_feature_artifacts(self):
        experiment = self.tmp / "experiment"
        feature = experiment / "3_feature768/a_b.npy"
        coarse = experiment / "2a_f0/a_b.wav.npy"
        nsf = experiment / "2b-f0nsf/a_b.wav.npy"
        for path in (feature, coarse, nsf):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"\x93NUMPY synthetic " + path.name.encode())
        # a_c gets a feature only: its manifest row must say "incomplete", not lie.
        partial = experiment / "3_feature768/a_c.npy"
        partial.parent.mkdir(parents=True, exist_ok=True)
        partial.write_bytes(b"\x93NUMPY partial")
        self.stage(experiment=experiment)
        rows = rvc_dataset.read_index(self.output / "index.tsv")
        self.assertEqual(rvc_dataset.index_errors(rows), [])
        by_path = {row["path"]: row for row in rows}
        train = by_path["a/b.wav"]
        self.assertEqual(train["source_id"], "alpha/a/b.wav")
        self.assertEqual(train["source_group"], "g1")
        self.assertEqual(train["source_sha256"],
                         hashlib.sha256((self.source / "a/b.wav").read_bytes()).hexdigest())
        self.assertEqual(train["sha256"], hashlib.sha256(
            (self.output / train["wav_path"]).read_bytes()).hexdigest())
        self.assertEqual(train["owner"], "alpha")
        self.assertEqual(train["owner_basis"], "manifest_speaker")
        self.assertEqual(train["artifact_status"], "bound")
        self.assertEqual(train["feature_path"], "3_feature768/a_b.npy")
        self.assertEqual(train["feature_sha256"],
                         hashlib.sha256(feature.read_bytes()).hexdigest())
        self.assertEqual(train["f0a_sha256"], hashlib.sha256(coarse.read_bytes()).hexdigest())
        self.assertEqual(train["f0b_sha256"], hashlib.sha256(nsf.read_bytes()).hexdigest())
        self.assertEqual(by_path["a/c.wav"]["artifact_status"], "incomplete")
        self.assertEqual(by_path["a/c.wav"]["f0a_sha256"], "")
        trace = rvc_dataset.source_trace(rows)
        self.assertIs(trace[("slice", "dataset/alpha/train/a_b.wav")], train)
        self.assertIs(trace[("feature", "3_feature768/a_b.npy")], train)
        self.assertIs(trace[("f0a", "2a_f0/a_b.wav.npy")], train)
        # Round trip through the serialized manifest keeps every binding.
        rvc_dataset.write_index(self.tmp / "roundtrip.tsv", rows)
        reread = {row["path"]: row for row in rvc_dataset.read_index(self.tmp / "roundtrip.tsv")}
        self.assertEqual(reread["a/b.wav"]["feature_sha256"], train["feature_sha256"])
        self.assertEqual(reread["a/b.wav"]["source_sha256"], train["source_sha256"])
        self.assertEqual(reread["a/b.wav"]["source_id"], "alpha/a/b.wav")
        dotted = dict(train, wav_path="dataset/alpha/train/a.b.wav",
                      feature_path="3_feature768/a.b.npy",
                      f0a_path="2a_f0/a.b.wav.npy",
                      f0b_path="2b-f0nsf/a.b.wav.npy")
        self.assertEqual(rvc_dataset.index_errors([dotted]), [])

    def test_no_f0_experiment_binds_feature_only_and_stays_truthful(self):
        experiment = self.tmp / "experiment_nof0"
        feature = experiment / "3_feature768/a_b.npy"
        feature.parent.mkdir(parents=True, exist_ok=True)
        feature.write_bytes(b"\x93NUMPY synthetic no-f0")
        self.stage(experiment=experiment, f0=False)
        rows = rvc_dataset.read_index(self.output / "index.tsv")
        self.assertEqual(rvc_dataset.index_errors(rows), [])
        by_path = {row["path"]: row for row in rows}
        train = by_path["a/b.wav"]
        self.assertEqual(train["artifact_status"], "bound")
        self.assertEqual(train["feature_path"], "3_feature768/a_b.npy")
        self.assertEqual(train["feature_sha256"],
                         hashlib.sha256(feature.read_bytes()).hexdigest())
        self.assertEqual((train["f0a_path"], train["f0a_sha256"]), ("", ""))
        self.assertEqual((train["f0b_path"], train["f0b_sha256"]), ("", ""))
        # feature stays mandatory even without F0: a_c has no feature, so it
        # must stay incomplete instead of claiming a bound dataset.
        self.assertEqual(by_path["a/c.wav"]["artifact_status"], "incomplete")
        forged = dict(train, artifact_status="bound", feature_sha256="")
        self.assertTrue(any("bound artifacts are missing hashes" in error
                            for error in rvc_dataset.index_errors([forged])))

    def test_staging_without_experiment_never_claims_artifact_absence(self):
        result = self.stage()
        self.assertEqual(len(result["rows"]), 2)
        rows = rvc_dataset.read_index(self.output / "index.tsv")
        self.assertEqual(rvc_dataset.index_errors(rows), [])
        for row in rows:
            self.assertEqual(row["artifact_status"], "")
            self.assertNotIn(row["artifact_status"], ("missing", "bound"))
            self.assertEqual((row["feature_path"], row["feature_sha256"]), ("", ""))

    def test_exclusions_keep_exact_reason_and_count_every_rejected_row(self):
        self.append_rows([
            ("merasmus", "halloween_merasmus/sf12_bcon_test.wav", 0.5, "g4", "train", ""),
            ("alpha", "mvm/norm/robot.wav", 0.5, "g5", "train", ""),
            ("unknown", "scout/queen.wav", 0.5, "g6", "train", ""),
            ("alpha", "missing.wav", 0.5, "g7", "train", ""),
            ("alpha", "bad.wav", 0.5, "g8", "train", ""),
        ])
        for rel in ("halloween_merasmus/sf12_bcon_test.wav", "mvm/norm/robot.wav",
                    "scout/queen.wav"):
            self.add_source(rel)
        (self.source / "bad.wav").write_bytes(b"not a decodable audio stream")
        result = self.stage()
        self.assertEqual({row["path"] for row in result["rows"]}, {"a/b.wav", "a/c.wav"})
        self.assertEqual(result["exclusion_counts"], {
            "corrupt": 1, "dropped": 1, "missing-source": 1, "owner-rejected": 1,
            "unknown": 1, "variant": 1})
        # Every manifest row is either staged or explained; nothing is dropped silently.
        total = len(result["rows"]) + len(result["exclusions"])
        self.assertEqual(total, 8)
        with (self.output / "exclusions.tsv").open(newline="") as handle:
            written = list(csv.DictReader(handle, delimiter="\t"))
        self.assertEqual(written, result["exclusions"])
        by_path = {row["path"]: row for row in written}
        self.assertEqual(by_path["halloween_merasmus/sf12_bcon_test.wav"]["category"],
                         "owner-rejected")
        self.assertEqual(by_path["halloween_merasmus/sf12_bcon_test.wav"]["reason"],
                         "voice owned by bombinomicon")
        self.assertEqual(by_path["halloween_merasmus/sf12_bcon_test.wav"]["owner"],
                         "bombinomicon")
        self.assertEqual(by_path["halloween_merasmus/sf12_bcon_test.wav"]["owner_basis"],
                         "reference_set_path_rule")
        self.assertEqual(by_path["halloween_merasmus/sf12_bcon_test.wav"]["source_sha256"],
                         hashlib.sha256((self.source / "halloween_merasmus/"
                                         "sf12_bcon_test.wav").read_bytes()).hexdigest())
        self.assertEqual(by_path["mvm/norm/robot.wav"]["category"], "variant")
        self.assertEqual(by_path["mvm/norm/robot.wav"]["reason"],
                         "robot-processed MvM variant; identity training uses clean voice")
        self.assertEqual(by_path["a/d.wav"]["category"], "dropped")
        self.assertEqual(by_path["a/d.wav"]["reason"], "manifest role 'excluded'")
        self.assertEqual(by_path["missing.wav"]["category"], "missing-source")
        self.assertTrue(by_path["missing.wav"]["reason"].startswith("missing source"))
        self.assertEqual(by_path["bad.wav"]["category"], "corrupt")
        for item in written:
            self.assertIn(item["category"], rvc_dataset.EXCLUSION_CATEGORIES)

    def test_unknown_performer_stays_unknown_and_is_never_guessed(self):
        self.assertIn('category="unknown"', rvc_dataset.__doc__)
        self.assertEqual(rvc_dataset.owner_record("", "scout/x.mp3"),
                         ("unknown", "unknown"))
        self.assertEqual(rvc_dataset.owner_record("unknown", "sf12_bcon/x.mp3"),
                         ("unknown", "unknown"))
        self.assertEqual(rvc_dataset.owner_record("  ", "pyro/x.mp3"),
                         ("unknown", "unknown"))
        self.assertEqual(rvc_dataset.owner_record("pyro", "spy_like/x.mp3"),
                         ("pyro", "manifest_speaker"))
        self.assertEqual(rvc_dataset.owner_record(
            "merasmus", "halloween_merasmus/sf12_bcon_test.mp3"),
            ("bombinomicon", "reference_set_path_rule"))
        self.append_rows([("unknown", "scout/queen.wav", 0.5, "g4", "train", "")])
        self.add_source("scout/queen.wav")
        result = self.stage()
        self.assertEqual({row["path"] for row in result["rows"]}, {"a/b.wav", "a/c.wav"})
        self.assertFalse((self.output / "dataset/unknown").exists())
        unknown = [row for row in result["exclusions"] if row["path"] == "scout/queen.wav"]
        self.assertEqual(len(unknown), 1)
        self.assertEqual(unknown[0]["owner"], "unknown")
        self.assertEqual(unknown[0]["owner_basis"], "unknown")
        self.assertEqual(unknown[0]["category"], "unknown")
        manifest_owners = {row["owner"] for row in result["rows"]}
        self.assertNotIn("scout", manifest_owners)
        self.assertNotIn("unknown", manifest_owners)
        forged = dict(rvc_dataset.read_index(self.output / "index.tsv")[0])
        forged["owner"] = "bombinomicon"
        self.assertTrue(any("owner" in error
                            for error in rvc_dataset.index_errors([forged])))
        forged["owner"], forged["owner_basis"] = "unknown", "manifest_speaker"
        self.assertTrue(any("guessing basis" in error
                            for error in rvc_dataset.index_errors([forged])))

    def test_manifest_serialization_carries_no_audio_payload(self):
        self.stage()
        index = (self.output / "index.tsv").read_bytes()
        exclusions = (self.output / "exclusions.tsv").read_bytes()
        for payload in (index, exclusions):
            for magic in (b"RIFF", b"ID3", b"OggS", b"fLaC", b"\x00"):
                self.assertNotIn(magic, payload)
            payload.decode("utf-8")
        header = index.splitlines()[0].decode("utf-8").split("\t")
        self.assertEqual(header, list(rvc_dataset.INDEX_FIELDS))
        rows = rvc_dataset.read_index(self.output / "index.tsv")
        self.assertEqual(len(rows), 2)
        for row in rows:
            self.assertEqual(len(row), len(rvc_dataset.INDEX_FIELDS))
            self.assertFalse(any("pcm" in value.lower() or "audio/" in value.lower()
                                 for value in row.values() if value))


if __name__ == "__main__": unittest.main()
