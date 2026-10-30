from __future__ import annotations

from array import array
import hashlib
import importlib
import inspect
import tempfile
from pathlib import Path
import unittest
import wave

from mapping import path_map
from pipeline import audio_mastering


class PathMapTests(unittest.TestCase):
    def test_corpus_map_is_complete_and_audits_cleanly(self):
        entries = path_map.build_path_map()
        self.assertEqual(len(entries), 12728)
        self.assertEqual(path_map.audit_path_map(entries), [])
        self.assertEqual(sum(entry.verdict == "translate" for entry in entries), 11933)
        self.assertEqual(sum(entry.verdict == "drop" for entry in entries), 795)
        self.assertEqual(sum(entry.verdict == "carry" for entry in entries), 0)
        self.assertEqual(sum(entry.container == "mp3" for entry in entries), 12668)
        self.assertEqual(sum(entry.container == "wav" for entry in entries), 60)

    def test_translation_index_contains_corpus_ids(self):
        entries = path_map.by_line_id()
        self.assertEqual(len(entries), 12006)
        self.assertEqual(entries["ENGIN-0503"].verdict, "drop")
        self.assertEqual(entries["DEMOM-0235"].verdict, "drop")
        self.assertEqual(entries["SCOUT-0001"].verdict, "translate")
        self.assertIn("SCOUT-0001", entries)
        self.assertIn("HEAVY-0001", entries)
        self.assertEqual(path_map.by_rel_path().__len__(), 12728)


class TimingTests(unittest.TestCase):
    def test_trim_preserves_speech_and_padding(self):
        samples = array("h", [0] * 100 + [12000] * 100 + [0] * 100)
        trimmed = audio_mastering.trim_silence_pcm16(samples, 1000, pad_s=0.01)
        self.assertEqual(len(trimmed), 120)
        self.assertEqual(trimmed[10:110], array("h", [12000] * 100))

    def test_explicit_intervals_keep_quiet_onset_final_consonant_breath_and_beat(self):
        # Quiet speech and breathing lie below the existing -45 dBFS gate;
        # the silent beat at the end is intentional, not trim padding.
        samples = array("h", [0] * 20 + [80] * 20 + [0] * 10
                        + [12000] * 40 + [70] * 10 + [0] * 10
                        + [60] * 10 + [0] * 20)
        trimmed = audio_mastering.trim_silence_pcm16(
            samples, 1000, pad_s=0,
            preserve_intervals_s=((0.02, 0.04), (0.09, 0.10),
                                  (0.11, 0.12), (0.12, 0.14)))
        self.assertEqual(trimmed, samples[20:140])

    def test_explicit_intervals_keep_entire_silent_beat_without_detected_speech(self):
        samples = array("h", [0] * 40 + [50] * 10 + [0] * 50)
        self.assertEqual(audio_mastering.trim_silence_pcm16(
            samples, 1000, pad_s=0, preserve_intervals_s=((0.04, 0.07),)),
            samples[40:70])

    def test_invalid_preservation_interval_rejected(self):
        samples = array("h", [0] * 100)
        for invalid in (((-0.01, 0.01),), ((0.07, 0.06),),
                        ((0, 0.101),), ((0, float("nan")),)):
            with self.subTest(interval=invalid), self.assertRaises(ValueError):
                audio_mastering.trim_silence_pcm16(
                    samples, 1000, preserve_intervals_s=invalid)

    def test_tempo_budget_and_clamp(self):
        policy = audio_mastering.TimingPolicy()
        self.assertEqual(audio_mastering.compute_tempo_adjustment(10, 9.5, policy)["atempo"], 1.0)
        moderate = audio_mastering.compute_tempo_adjustment(11.5, 10, policy)
        self.assertAlmostEqual(moderate["atempo"], 1.15)
        self.assertFalse(moderate["overrun"])
        extreme = audio_mastering.compute_tempo_adjustment(20, 10, policy)
        self.assertEqual(extreme["atempo"], policy.max_atempo)
        self.assertTrue(extreme["overrun"])

    def test_normalize_reaches_loudness_without_clipping(self):
        samples = array("h", [1000, -1000] * 1000)
        normalized, stats = audio_mastering.normalize_pcm16(samples)
        self.assertLessEqual(max(abs(x) for x in normalized), 29205)
        self.assertAlmostEqual(stats["output_rms_dbfs"], -18.0, delta=0.1)
        self.assertAlmostEqual(stats["output_peak_dbfs"], -18.0, delta=0.1)


class MasteringIOTests(unittest.TestCase):
    def test_mastering_forwards_explicit_trim_intervals_to_pcm_result(self):
        with tempfile.TemporaryDirectory(dir="bin/staging") as tmp:
            root = Path(tmp)
            source, target = root / "source.wav", root / "master.wav"
            samples = array("h", [0] * 200 + [80] * 100 + [10000, -10000] * 50
                            + [70] * 100 + [0] * 200)
            with wave.open(str(source), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(1000)
                handle.writeframes(samples.tobytes())
            result = audio_mastering.master_audio(
                source, target, tmp_dir=root,
                mastering=audio_mastering.MasteringPolicy(sample_rate=1000),
                preserve_intervals_s=((0.2, 0.3), (0.4, 0.5)))
            self.assertEqual(result["trimmed_seconds"], 0.3)
            with wave.open(str(target), "rb") as handle:
                self.assertEqual(handle.getnframes(), 300)

    def test_master_wav_and_mp3_are_valid_outputs(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "bin/staging") as tmp:
            root = Path(tmp)
            source = root / "source.wav"
            with wave.open(str(source), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(44100)
                handle.writeframes(array("h", [8000, -8000] * 2205).tobytes())
            wav_target = root / "master.wav"
            result = audio_mastering.master_audio(source, wav_target)
            self.assertTrue(wav_target.is_file())
            self.assertEqual(len(result["sha256"]), 64)
            with wave.open(str(wav_target), "rb") as handle:
                self.assertEqual(handle.getframerate(), 44100)
                self.assertEqual(handle.getsampwidth(), 2)
            mp3_target = root / "master.mp3"
            audio_mastering.master_audio(source, mp3_target)
            self.assertTrue(mp3_target.is_file())
            self.assertGreater(mp3_target.stat().st_size, 0)

    def test_reference_loudness_matching_limits_high_crest_factor_audio(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parents[1] / "bin/staging") as tmp:
            root = Path(tmp)
            source = root / "speech.wav"
            reference = root / "reference.wav"
            target = root / "mastered.wav"

            def write(path, samples):
                with wave.open(str(path), "wb") as handle:
                    handle.setnchannels(1)
                    handle.setsampwidth(2)
                    handle.setframerate(44100)
                    handle.writeframes(array("h", samples).tobytes())

            quiet_level = round(32767 * 10 ** (-23 / 20))
            reference_level = round(32767 * 10 ** (-13 / 20))
            source_samples = [quiet_level if index % 2 else -quiet_level for index in range(44100)]
            source_samples[0] = round(32767 * 10 ** (-2 / 20))
            write(source, source_samples)
            write(reference, [reference_level if index % 2 else -reference_level
                              for index in range(44100)])

            result = audio_mastering.master_audio(source, target, reference_audio=reference)

            self.assertAlmostEqual(result["mastering"]["reference_rms_dbfs"], -13.0, delta=0.1)
            self.assertAlmostEqual(result["mastering"]["output_rms_dbfs"], -13.0, delta=1.0)
            self.assertLessEqual(result["mastering"]["output_peak_dbfs"], -0.5)

    def test_timed_mastering_rejects_unfittable_audio_without_replacing_output(self):
        with tempfile.TemporaryDirectory(dir="bin/staging") as tmp:
            root = Path(tmp)
            source, target = root / "long.wav", root / "accepted.wav"
            with wave.open(str(source), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(8000)
                handle.writeframes(array("h", [9000, -9000] * 8000).tobytes())
            target.write_bytes(b"previous accepted take")
            with self.assertRaisesRegex(ValueError, "timing_review_required"):
                audio_mastering.master_audio(source, target, target_seconds=1.0,
                                             reject_unfittable=True, tmp_dir=root)
            self.assertEqual(target.read_bytes(), b"previous accepted take")
            self.assertFalse((root / "accepted.staging.wav").exists())
            # Diagnostic generation may still retain a clamped overlong take.
            diagnostic = audio_mastering.master_audio(source, root / "preview.wav",
                                                       target_seconds=1.0, tmp_dir=root)
            self.assertTrue(diagnostic["timing"]["overrun"])

    def test_timed_mastering_fits_moderate_overrun_with_pitch_preserving_atempo(self):
        with tempfile.TemporaryDirectory(dir="bin/staging") as tmp:
            root = Path(tmp)
            source, target = root / "long.wav", root / "fitted.wav"
            with wave.open(str(source), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(8000)
                handle.writeframes(array("h", [9000, -9000] * 4600).tobytes())
            result = audio_mastering.master_audio(source, target, target_seconds=1.0,
                                                   reject_unfittable=True, tmp_dir=root)
            self.assertTrue(target.is_file())
            self.assertFalse(result["timing"]["overrun"])
            self.assertAlmostEqual(result["timing"]["atempo"], 1.15, delta=0.002)

    def test_pipeline_has_no_project_specific_imports(self):
        source = inspect.getsource(importlib.import_module("pipeline.audio_mastering"))
        for forbidden in ("mapping", "qa", "run"):
            self.assertNotRegex(source, rf"(?m)^\s*(?:from|import)\s+{forbidden}(?:\.|\s|$)")
        self.assertNotIn("tf2", source.lower())

    def test_overlay_is_idempotent_and_detects_corruption(self):
        with tempfile.TemporaryDirectory(dir="bin/staging") as tmp:
            root = Path(tmp)
            source = root / "source.bin"
            source.write_bytes(b"sample payload")
            item = audio_mastering.EmitItem(source, "nested/audio.bin")
            first = audio_mastering.emit_overlay([item], root / "overlay")
            second = audio_mastering.emit_overlay([item], root / "overlay")
            self.assertEqual((first["wrote"], first["kept"]), (1, 0))
            self.assertEqual((second["wrote"], second["kept"]), (0, 1))
            self.assertEqual(audio_mastering.verify_overlay([item], root / "overlay"), [])
            (root / "overlay/nested/audio.bin").write_bytes(b"corrupt")
            self.assertTrue(audio_mastering.verify_overlay([item], root / "overlay"))

    def test_emit_prevalidates_all_targets_before_replacing_any(self):
        with tempfile.TemporaryDirectory(dir="bin/staging") as tmp:
            root = Path(tmp)
            first_source = root / "first.bin"
            second_source = root / "second.bin"
            first_source.write_bytes(b"replacement")
            second_source.write_bytes(b"external")
            overlay = root / "overlay"
            (overlay / "voice").mkdir(parents=True)
            first_target = overlay / "voice/first.bin"
            first_target.write_bytes(b"original")
            external = root / "external"
            external.mkdir()
            (overlay / "voice/escape").symlink_to(external, target_is_directory=True)
            items = [audio_mastering.EmitItem(first_source, "voice/first.bin"),
                     audio_mastering.EmitItem(second_source, "voice/escape/second.bin")]
            with self.assertRaises((ValueError, OSError)):
                audio_mastering.emit_overlay(items, overlay)
            self.assertEqual(first_target.read_bytes(), b"original")
            self.assertFalse((external / "second.bin").exists())


class MasteringCaptureTests(unittest.TestCase):
    """T6.57.capture.master: pre/post mastering PCM identities and effective
    options at the processing boundary; failures retain prior bytes."""

    def _write_wav(self, path, samples, rate=44100):
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate)
            handle.writeframes(array("h", samples).tobytes())

    def test_result_carries_pre_post_pcm_identities_and_effective_options(self):
        with tempfile.TemporaryDirectory(dir="bin/staging") as tmp:
            root = Path(tmp)
            source, target = root / "source.wav", root / "master.wav"
            self._write_wav(source, [8000, -8000] * 2205)
            result = audio_mastering.master_audio(source, target, tmp_dir=root,
                                                  mastering=audio_mastering.MasteringPolicy(
                                                      sample_rate=44100,
                                                      target_rms_dbfs=-16.0,
                                                      target_peak_dbfs=-1.5))
            pre = result["pre_master"]
            post = result["post_master"]
            self.assertEqual(pre["sha256"],
                             hashlib.sha256(source.read_bytes()).hexdigest())
            self.assertEqual(pre["bytes"], source.stat().st_size)
            self.assertEqual(post["sha256"], result["sha256"])
            self.assertEqual(post["bytes"], target.stat().st_size)
            options = result["options"]
            self.assertEqual(options["mastering"]["target_rms_dbfs"], -16.0)
            self.assertEqual(options["mastering"]["target_peak_dbfs"], -1.5)
            self.assertEqual(options["mastering"]["sample_rate"], 44100)
            self.assertEqual(options["mastering"]["channels"], 1)
            self.assertIn("max_gain_db", options["mastering"])
            self.assertIn("soft_clip", options["mastering"])
            self.assertIn("silence_threshold_db", options["timing"])
            self.assertIn("pad_silence_s", options["timing"])
            self.assertIn("atempo", options["timing"])

    def test_failed_mastering_retains_the_prior_accepted_bytes(self):
        with tempfile.TemporaryDirectory(dir="bin/staging") as tmp:
            root = Path(tmp)
            source, target = root / "source.wav", root / "master.wav"
            self._write_wav(source, [8000, -8000] * 2205)
            prior = b"previously accepted mastered bytes"
            target.write_bytes(prior)
            broken = root / "broken.wav"
            broken.write_bytes(b"not a wav at all")
            def runner(command, **kwargs):
                raise OSError("ffmpeg unavailable")
            with self.assertRaises((ValueError, OSError, wave.Error)):
                audio_mastering.master_audio(broken, target, tmp_dir=root,
                                             runner=runner)
            self.assertEqual(target.read_bytes(), prior)


if __name__ == "__main__":
    unittest.main()
