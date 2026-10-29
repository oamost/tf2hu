"""Exact-frame, source-bound turn composition; no synthesis or game fixtures."""

from __future__ import annotations

import hashlib
import importlib
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock
import wave


ROOT = Path(__file__).resolve().parents[1]


class AudioCompositionTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(importlib.util.find_spec("pipeline.audio_composition"),
                             "the timed PCM16 compositor is not implemented")
        self.api = importlib.import_module("pipeline.audio_composition")
        self.directory = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def source(self, name, samples, *, channels=1, rate=8000, width=2):
        path = self.root / name
        with wave.open(str(path), "wb") as handle:
            handle.setnchannels(channels)
            handle.setsampwidth(width)
            handle.setframerate(rate)
            payload = (struct.pack("<" + "h" * len(samples), *samples)
                       if width == 2 else bytes(samples))
            handle.writeframes(payload)
        return path

    def turn(self, name, samples, start=0, **options):
        path = self.source(f"{name}.wav", samples, **options)
        return self.api.CompositionTurn(
            name, path, start, hashlib.sha256(path.read_bytes()).hexdigest())

    def read(self, path):
        with wave.open(str(path), "rb") as handle:
            rate, channels = handle.getframerate(), handle.getnchannels()
            payload = handle.readframes(handle.getnframes())
        return list(struct.unpack("<" + "h" * (len(payload) // 2), payload)), rate, channels

    def compose(self, turns, **options):
        options.setdefault("expected_turn_ids", tuple(t.turn_id for t in turns))
        return self.api.compose_pcm16(turns, self.root / "scene.wav", **options)

    def test_exact_frame_offsets_preserve_gaps_and_tail(self):
        a = self.turn("a", [100, -100], 2)
        b = self.turn("b", [400, 500], 6)
        result = self.compose([a, b], total_frames=10)
        self.assertEqual(self.read(self.root / "scene.wav"),
                         ([0, 0, 100, -100, 0, 0, 400, 500, 0, 0], 8000, 1))
        self.assertEqual(result.frames, 10)
        self.assertEqual(result.sample_rate, 8000)
        self.assertEqual(result.channels, 1)
        self.assertEqual(result.clipped_samples, 0)
        self.assertEqual(result.output_sha256,
                         hashlib.sha256((self.root / "scene.wav").read_bytes()).hexdigest())
        self.assertEqual([(t.turn_id, t.start_frame, t.frames, t.source_sha256)
                          for t in result.turns],
                         [("a", 2, 2, a.source_sha256), ("b", 6, 2, b.source_sha256)])

    def test_overlap_requires_explicit_pair_permission(self):
        a = self.turn("a", [100, 200])
        b = self.turn("b", [300], 1)
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.compose([a, b])
        self.compose([a, b], allowed_overlaps=frozenset({("a", "b")}))
        self.assertEqual(self.read(self.root / "scene.wav")[0], [100, 500])

    def test_overlap_sums_in_wide_type_and_saturates_only_after_all_turns(self):
        turns = [self.turn("a", [30000, -30000]),
                 self.turn("b", [30000, -30000]),
                 self.turn("c", [-30000, 30000])]
        pairs = frozenset({("a", "b"), ("a", "c"), ("b", "c")})
        first = self.compose(turns, allowed_overlaps=pairs)
        original = (self.root / "scene.wav").read_bytes()
        self.assertEqual(self.read(self.root / "scene.wav")[0], [30000, -30000])
        self.assertEqual(first.clipped_samples, 0)
        second = self.compose(list(reversed(turns)), allowed_overlaps=pairs)
        self.assertEqual((self.root / "scene.wav").read_bytes(), original)
        self.assertEqual(first, second)

    def test_saturation_never_wraps_positive_or_negative_pcm(self):
        a = self.turn("a", [30000, -30000])
        b = self.turn("b", [30000, -30000])
        result = self.compose([a, b], allowed_overlaps=frozenset({("a", "b")}))
        self.assertEqual(self.read(self.root / "scene.wav")[0], [32767, -32768])
        self.assertEqual(result.clipped_samples, 2)

    def test_offsets_are_frames_not_interleaved_samples(self):
        turn = self.turn("stereo", [10, 20, 30, 40], 1, channels=2)
        self.compose([turn], total_frames=4)
        self.assertEqual(self.read(self.root / "scene.wav"),
                         ([0, 0, 10, 20, 30, 40, 0, 0], 8000, 2))

    def test_missing_extra_duplicate_or_blank_ids_fail_without_publication(self):
        a = self.turn("a", [1])
        b = self.turn("b", [2], 1)
        cases = [([a], ("a", "missing")), ([a, b], ("a",)),
                 ([a, a], ("a",)), ([a], ("a", "a")), ([a], ("",))]
        for turns, expected in cases:
            with self.subTest(expected=expected, turns=len(turns)):
                with self.assertRaises(ValueError):
                    self.compose(turns, expected_turn_ids=expected)
                self.assertFalse((self.root / "scene.wav").exists())

    def test_same_size_replacement_does_not_match_supplied_source_hash(self):
        turn = self.turn("a", [100, -100])
        self.source("a.wav", [200, -200])
        with self.assertRaisesRegex(ValueError, "hash"):
            self.compose([turn])
        self.assertFalse((self.root / "scene.wav").exists())

    def test_mismatched_formats_and_non_pcm16_fail_closed(self):
        a = self.turn("a", [10])
        others = [self.turn("rate", [20], rate=16000),
                  self.turn("channels", [20, 30], channels=2),
                  self.turn("width", [128], width=1)]
        for other in others:
            with self.subTest(other=other.turn_id):
                with self.assertRaises(ValueError):
                    self.compose([a, other])
                self.assertFalse((self.root / "scene.wav").exists())

    def test_invalid_offsets_empty_turns_and_truncating_timeline_are_rejected(self):
        for start in (-1, True, 0.5):
            with self.subTest(start=start):
                with self.assertRaises(ValueError):
                    self.compose([self.turn("a", [10], start)])
        with self.assertRaises(ValueError):
            self.compose([])
        with self.assertRaises(ValueError):
            self.compose([self.turn("empty", [])])
        for length in (1, -1, True, 2.5):
            with self.subTest(length=length):
                with self.assertRaises(ValueError):
                    self.compose([self.turn("a", [1, 2], 1)], total_frames=length)

    def test_undeclared_pair_in_three_way_overlap_still_fails(self):
        turns = [self.turn(name, [100]) for name in ("a", "b", "c")]
        with self.assertRaisesRegex(ValueError, "overlap"):
            self.compose(turns, allowed_overlaps=frozenset({("a", "b"), ("b", "c")}))

    def test_unknown_or_self_overlap_permissions_are_rejected(self):
        a = self.turn("a", [100])
        for pairs in (frozenset({("a", "missing")}), frozenset({("a", "a")})):
            with self.subTest(pairs=pairs):
                with self.assertRaises(ValueError):
                    self.compose([a], allowed_overlaps=pairs)

    def test_failed_replace_preserves_prior_output_and_cleans_staging(self):
        a = self.turn("a", [100])
        output = self.root / "scene.wav"
        output.write_bytes(b"prior accepted bytes")
        before = set(self.root.iterdir())
        with mock.patch("pipeline.audio_composition.os.replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.compose([a])
        self.assertEqual(output.read_bytes(), b"prior accepted bytes")
        self.assertEqual(set(self.root.iterdir()), before)

    def test_bad_source_preserves_prior_output(self):
        a = self.turn("a", [100])
        output = self.root / "scene.wav"
        output.write_bytes(b"prior")
        a.source_path.write_bytes(b"not a WAV")
        with self.assertRaises(ValueError):
            self.compose([a])
        self.assertEqual(output.read_bytes(), b"prior")

    def test_output_cannot_overwrite_a_source_or_follow_symlinks(self):
        a = self.turn("a", [100])
        before = a.source_path.read_bytes()
        with self.assertRaises(ValueError):
            self.api.compose_pcm16([a], a.source_path, expected_turn_ids=("a",))
        output = self.root / "scene.wav"
        output.symlink_to(a.source_path)
        with self.assertRaises(ValueError):
            self.compose([a])
        self.assertEqual(a.source_path.read_bytes(), before)

    def test_truncated_but_hash_matching_source_is_not_partial_success(self):
        source = self.source("short.wav", [100, 200, 300])
        source.write_bytes(source.read_bytes()[:-2])
        turn = self.api.CompositionTurn(
            "short", source, 0, hashlib.sha256(source.read_bytes()).hexdigest())
        with self.assertRaisesRegex(ValueError, "truncated"):
            self.compose([turn])
        self.assertFalse((self.root / "scene.wav").exists())

    def test_valid_hash_for_non_wave_bytes_does_not_authorize_decode(self):
        source = self.root / "bad.wav"
        source.write_bytes(b"not audio, but the hash is correct")
        turn = self.api.CompositionTurn(
            "bad", source, 0, hashlib.sha256(source.read_bytes()).hexdigest())
        with self.assertRaisesRegex(ValueError, "invalid"):
            self.compose([turn])

    def test_symlinked_source_is_rejected_even_with_matching_bytes(self):
        turn = self.turn("a", [100])
        link = self.root / "link.wav"
        link.symlink_to(turn.source_path)
        alias = self.api.CompositionTurn("alias", link, 0, turn.source_sha256)
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.compose([alias])

    def test_adjacent_turns_do_not_need_overlap_permission(self):
        a = self.turn("a", [100, 200])
        b = self.turn("b", [300, 400], 2)
        self.compose([a, b])
        self.assertEqual(self.read(self.root / "scene.wav")[0], [100, 200, 300, 400])


if __name__ == "__main__":
    unittest.main()
