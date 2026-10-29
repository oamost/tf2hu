"""Contract tests for the attempt/stage lineage records and their producers."""

from __future__ import annotations

import hashlib
import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from pipeline import drama3_adapter as adapter
from pipeline import take_lineage as lineage
from pipeline import voice_synth
from pipeline.rvc_seed import derive_line_seed
from pipeline.synthesis_request import Reference, Sampling

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "thirdparty" / "tmp"


def wav_bytes(*, frames: int = 4410, value: int = 1000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(44100)
        wav.writeframes(value.to_bytes(2, "little", signed=True) * frames)
    return buffer.getvalue()


def temp_dir() -> tempfile.TemporaryDirectory:
    TMP.mkdir(parents=True, exist_ok=True)
    return tempfile.TemporaryDirectory(dir=TMP)


def _ref(index: int, text: str, audio: bytes) -> lineage.ReferenceEvidence:
    return lineage.reference_evidence(index, text, audio)


def _request(text: str = "Szia.", audio: bytes = b"ref-audio",
             options: dict | None = None, serialized=None) -> lineage.RequestEvidence:
    return lineage.request_evidence(
        task="clon", text=text,
        options=options if options is not None else {"seed": 42, "top_k": 30},
        references=(_ref(0, "szia", audio),), serialized=serialized)


def _complete_stage(**overrides) -> lineage.StageRecord:
    values = dict(stage="raw", component="component", component_version="1",
                  status="complete", options={"b": 2, "a": 1}, seed=7,
                  input_sha256="a" * 64, output_sha256="b" * 64,
                  output_bytes=12, artifact="/owned/out.wav",
                  detail={"ordered": [1, 2]})
    values.update(overrides)
    return lineage.stage_record(**values)


class ContractTests(unittest.TestCase):
    def test_canonical_serialisation_is_deterministic_and_round_trips(self):
        first = _complete_stage(options={"b": 2, "a": 1})
        second = _complete_stage(options={"a": 1, "b": 2})
        self.assertEqual(lineage.canonical_json(first),
                         lineage.canonical_json(second))
        payload = lineage.record_to_dict(first)
        self.assertEqual(payload["schema"], lineage.SCHEMA)
        self.assertEqual(lineage.record_from_dict(json.loads(json.dumps(payload))),
                         first)

    def test_complete_or_unknown_identity_cannot_be_claimed_without_bytes(self):
        with self.assertRaises(ValueError):
            _complete_stage(output_sha256=None, output_bytes=None)
        with self.assertRaises(ValueError):
            _complete_stage(artifact=None)
        with self.assertRaises(ValueError):
            _complete_stage(input_sha256=None)
        invented = lineage.StageRecord(
            stage="raw", component="component", component_version="1",
            status="unknown", output_sha256="b" * 64, output_bytes=12)
        self.assertTrue(invented.problems())
        with self.assertRaises(ValueError):
            lineage.record_from_dict({**lineage.record_to_dict(invented)})
        missing = lineage.unknown_stage(stage="raw", component="component",
                                        component_version="1")
        self.assertIsNone(missing.output_sha256)
        self.assertIsNone(missing.output_bytes)
        self.assertIsNone(missing.seed)
        self.assertIsNone(missing.options)
        self.assertIsNone(lineage.artifact_evidence("/no/such/artifact.wav"))
        attempt = lineage.attempt_record(
            component="component", component_version="1", stage="raw",
            status="complete", outcome="accepted", attempt=0, seed=42, part=1,
            part_count=1, request=_request(), output_sha256="c" * 64,
            output_bytes=4, artifact="/owned/part.wav", selected=True)
        self.assertEqual(lineage.attempt_from_dict(
            lineage.attempt_to_dict(attempt)), attempt)

    def test_attempt_requires_a_failure_reason_and_measured_complete_bytes(self):
        request = _request()
        with self.assertRaises(ValueError):
            lineage.attempt_record(
                component="component", component_version="1", stage="raw",
                status="failed", outcome="missing_wav", attempt=0, seed=42,
                part=1, part_count=1, request=request, failure=None)
        with self.assertRaises(ValueError):
            lineage.attempt_record(
                component="component", component_version="1", stage="raw",
                status="complete", outcome="accepted", attempt=0, seed=42,
                part=1, part_count=1, request=request, output_sha256=None,
                output_bytes=None, artifact="/owned/out.wav", selected=True)
        unknown = lineage.attempt_record(
            component="component", component_version="1", stage="raw",
            status="unknown", outcome="absent", attempt=0, seed=None, part=1,
            part_count=1, request=None)
        self.assertIsNone(unknown.output_sha256)


class BatchRecordTests(unittest.TestCase):
    def test_part_split_is_bounded_and_parentage_is_explicit(self):
        batch = lineage.batch_record(batch_id="b1.p2", take_id="take-1",
                                     status="complete", part=2, part_count=3,
                                     parent_batch_id="b1", request_sha256="a" * 64)
        self.assertEqual(lineage.batch_from_dict(lineage.batch_to_dict(batch)), batch)
        with self.assertRaises(ValueError):
            lineage.batch_record(batch_id="b1", take_id="take-1", status="complete",
                                 part=4, part_count=3)
        with self.assertRaises(ValueError):
            lineage.batch_record(batch_id="b1", take_id="take-1", status="complete",
                                 parent_batch_id="b1")
        with self.assertRaises(ValueError):
            lineage.batch_record(batch_id="b1", take_id="", status="complete")

    def test_unknown_batch_cannot_claim_a_request_identity(self):
        with self.assertRaises(ValueError):
            lineage.batch_record(batch_id="b1", take_id="take-1", status="unknown",
                                 request_sha256="a" * 64)
        unknown = lineage.batch_record(batch_id="b1", take_id="take-1", status="unknown")
        self.assertIsNone(unknown.request_sha256)
        self.assertEqual(unknown.detail, {})

    def test_batch_serialisation_is_deterministic_and_versioned(self):
        first = lineage.batch_to_dict(lineage.batch_record(
            batch_id="b1", take_id="take-1", status="failed",
            detail={"x": [1, 2]}))
        second = lineage.batch_to_dict(lineage.batch_record(
            batch_id="b1", take_id="take-1", status="failed",
            detail={"x": [1, 2]}))
        self.assertEqual(first, second)
        self.assertEqual(first["schema"], lineage.SCHEMA)
        with self.assertRaises(ValueError):
            lineage.batch_from_dict({**first, "schema": "take_lineage/999"})

    def test_status_must_be_a_known_lifecycle_value(self):
        with self.assertRaises(ValueError):
            lineage.batch_record(batch_id="b1", take_id="take-1", status="finished")


class RequestIdentityTests(unittest.TestCase):
    def test_reference_paths_do_not_change_identity_but_bytes_do(self):
        with temp_dir() as directory:
            root = Path(directory)
            (root / "a.wav").write_bytes(b"same-bytes")
            (root / "b.wav").write_bytes(b"same-bytes")
            (root / "c.wav").write_bytes(b"different-bytes")
            first = _request(audio=(root / "a.wav").read_bytes())
            second = _request(audio=(root / "b.wav").read_bytes())
            changed = _request(audio=(root / "c.wav").read_bytes())
        self.assertEqual(first.identity_sha256, second.identity_sha256)
        self.assertNotEqual(first.identity_sha256, changed.identity_sha256)
        self.assertNotEqual(_request(text="Más.").identity_sha256,
                            first.identity_sha256)

    def test_aggregate_request_identity_is_order_bound(self):
        first = _request(text="Első.").identity_sha256
        second = _request(text="Második.").identity_sha256
        self.assertEqual(lineage.aggregate_request_identity([first, second]),
                         lineage.aggregate_request_identity([first, second]))
        self.assertNotEqual(lineage.aggregate_request_identity([first, second]),
                            lineage.aggregate_request_identity([second, first]))

    def test_serialized_request_hash_is_separate_from_content_identity(self):
        first = _request(serialized={"text": "Szia.", "output_path": "/one/x.wav"})
        second = _request(serialized={"text": "Szia.", "output_path": "/two/x.wav"})
        self.assertEqual(first.identity_sha256, second.identity_sha256)
        self.assertNotEqual(first.serialized_sha256, second.serialized_sha256)


class VoiceSynthLineageTests(unittest.TestCase):
    def _model_dir(self, root: Path, index: bytes | None = b"index-one") -> Path:
        model = root / "rvc-model"
        model.mkdir()
        weights = b"rvc-weights"
        (model / "model.pth").write_bytes(weights)
        (model / "provenance.txt").write_text(json.dumps({
            "model_hash": hashlib.sha256(weights).hexdigest(),
            "dataset_hash": "dataset"}), encoding="utf-8")
        if index is not None:
            (model / "index.faiss").write_bytes(index)
        return model

    @staticmethod
    def _adapter_runner(command, **kwargs):
        sequence = json.loads(Path(command[command.index("--request-sequence") + 1])
                              .read_text(encoding="utf-8"))
        out_dir = Path(command[command.index("--out-dir") + 1])
        for item in sequence:
            (out_dir / f"{item['id']}.wav").write_bytes(wav_bytes(value=1000))
        return SimpleNamespace(returncode=0, stderr="", stdout="\n".join(
            f"request id={item['id']} reached_limit=false" for item in sequence))

    @staticmethod
    def _rvc_runner(command, **kwargs):
        output = Path(command[command.index("--output") + 1])
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(wav_bytes(value=2000))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def _run(self, root: Path, profile: voice_synth.SpeakerVoiceProfile):
        line = voice_synth.SynthLineSpec(
            "line-1", "Szia.", output_path=str(root / "staging/drama3/line-1.wav"),
            sampling=Sampling(seed=42))
        with patch.object(adapter, "verify_pinned_assets",
                          return_value={"verified": True}), \
                patch("pipeline.rvc_convert.convert_batch",
                      self._rvc_convert):
            return voice_synth.synthesize_speaker_batch(
                profile, [line], staging_dir=root / "staging",
                adapter_runner=self._adapter_runner,
                rvc_runner=self._rvc_runner)

    def _rvc_convert(self, source, target, model_dir, *, params, runner):
        runner(["fake-rvc", "--output", str(target)])
        return {"items": [{"output_path": target,
                           "envelope_correlation": 0.99,
                           "duration_delta_s": 0.0, "problems": []}]}

    def test_raw_and_converted_stages_chain_hashes_and_actual_seed(self):
        with temp_dir() as directory:
            root = Path(directory)
            ref = root / "ref.wav"
            ref.write_bytes(wav_bytes(frames=100))
            model = self._model_dir(root)
            profile = voice_synth.SpeakerVoiceProfile(
                "speaker", (Reference(str(ref), "szia"),),
                sampling=Sampling(seed=42), rvc_model_dir=model,
                rvc_pitch=-2, rvc_index_rate=0.75, rvc_protect=0.33)
            result = self._run(root, profile)
            item = result["items"][0]
            raw, converted = item["stages"]
            raw_bytes = Path(item["output_path"]).read_bytes()
            converted_bytes = Path(item["final_wav_path"]).read_bytes()
            self.assertEqual(raw["status"], "complete")
            self.assertEqual(raw["output_sha256"],
                             hashlib.sha256(raw_bytes).hexdigest())
            self.assertEqual(converted["status"], "complete")
            self.assertEqual(converted["input_sha256"], raw["output_sha256"])
            self.assertEqual(converted["output_sha256"],
                             hashlib.sha256(converted_bytes).hexdigest())
            self.assertEqual(item["rvc_seed"], derive_line_seed("line-1", 42))
            self.assertEqual(converted["seed"], derive_line_seed("line-1", 42))
            self.assertEqual(converted["options"]["pitch"], -2)
            self.assertEqual(converted["options"]["index_rate"], 0.75)
            self.assertEqual(converted["detail"]["model_sha256"],
                             hashlib.sha256(b"rvc-weights").hexdigest())
            self.assertEqual(converted["detail"]["index_sha256"],
                             hashlib.sha256(b"index-one").hexdigest())
            self.assertEqual(converted["detail"]["preservation"]
                             ["envelope_correlation"], 0.99)
            self.assertEqual(result["lineage_version"], lineage.LINEAGE_VERSION)

    def test_changed_index_content_changes_stage_identity(self):
        with temp_dir() as directory:
            root = Path(directory)
            ref = root / "ref.wav"
            ref.write_bytes(wav_bytes(frames=100))
            model = self._model_dir(root)
            profile = voice_synth.SpeakerVoiceProfile(
                "speaker", (Reference(str(ref), "szia"),),
                sampling=Sampling(seed=42), rvc_model_dir=model)
            first = self._run(root / "one", profile)["items"][0]["stages"][1]
            (model / "index.faiss").write_bytes(b"index-two")
            second = self._run(root / "two", profile)["items"][0]["stages"][1]
            self.assertNotEqual(first["detail"]["index_sha256"],
                                second["detail"]["index_sha256"])
            self.assertNotEqual(lineage.canonical_json(first),
                                lineage.canonical_json(second))
            self.assertEqual(first["seed"], second["seed"])

    def test_rvc_identity_rejects_provenance_hash_mismatch(self):
        with temp_dir() as directory:
            root = Path(directory)
            model = self._model_dir(root)
            (model / "provenance.txt").write_text(json.dumps({
                "model_hash": "0" * 64, "dataset_hash": "dataset"}),
                encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "does not match provenance"):
                voice_synth._rvc_identity(model)

    def test_missing_index_records_effective_zero_rate(self):
        with temp_dir() as directory:
            root = Path(directory)
            ref = root / "ref.wav"
            ref.write_bytes(wav_bytes(frames=100))
            model = self._model_dir(root, index=None)
            profile = voice_synth.SpeakerVoiceProfile(
                "speaker", (Reference(str(ref), "szia"),),
                sampling=Sampling(seed=42), rvc_model_dir=model,
                rvc_index_rate=0.75)
            converted = self._run(root / "run", profile)["items"][0]["stages"][1]
            self.assertEqual(converted["options"]["index_rate"], 0.0)
            self.assertFalse(converted["detail"]["index_present"])
            self.assertIsNone(converted["detail"]["index_sha256"])
            self.assertIsNone(converted["detail"]["index_bytes"])

    def test_skipped_conversion_is_explicit_and_additive(self):
        with temp_dir() as directory:
            root = Path(directory)
            ref = root / "ref.wav"
            ref.write_bytes(wav_bytes(frames=100))
            profile = voice_synth.SpeakerVoiceProfile(
                "speaker", (Reference(str(ref), "szia"),),
                sampling=Sampling(seed=42))
            item = self._run(root, profile)["items"][0]
            raw, skipped = item["stages"]
            self.assertEqual([raw["status"], skipped["status"]],
                             ["complete", "skipped"])
            self.assertEqual(skipped["input_sha256"], raw["output_sha256"])
            self.assertIsNone(skipped["output_sha256"])
            self.assertNotIn("rvc_seed", item)
            self.assertEqual(Path(item["final_wav_path"]),
                             Path(item["output_path"]))


if __name__ == "__main__":
    unittest.main()
