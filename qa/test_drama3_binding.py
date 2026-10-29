"""Tests for the Drama 3 binding of a synthesis request.

This module is the only place that knows how Drama 3 spells things.  Its most
important test is not about our own code: it checks every option name we emit
against the model spec that ships with the engine, so a rename in the engine
shows up as a failing test instead of a silently ignored request option.
"""

import hashlib
import json
from types import SimpleNamespace
import unittest
from pathlib import Path

from pipeline import drama3_binding as d3
from pipeline import synthesis_request as sr

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "thirdparty/audio.cpp-drama3/model_specs/fish_drama3.json"
RUNTIME = ROOT / "thirdparty/audio.cpp-bin/runtime"
CLI = "audiocpp_cli"


def sample(**overrides):
    fields = dict(
        line_id="SCOUT-0001",
        text="Ez itt a képviselőm.",
        output_path="out/scout/SCOUT-0001.wav",
    )
    fields.update(overrides)
    return sr.Request(**fields)


def spec():
    with SPEC.open(encoding="utf-8") as handle:
        return json.load(handle)


class OptionNameTests(unittest.TestCase):
    def test_every_request_option_exists_in_the_model_spec(self):
        names = {o["name"] for o in spec()["options"]["request"]}
        emitted = set(d3.request_options(
            sample(references=(sr.Reference("ref/a.wav", "szöveg"),),
                   sampling=sr.Sampling(seed=1, max_tokens=64))))
        self.assertEqual(emitted - names, set())

    def test_every_session_option_exists_in_the_model_spec(self):
        names = {o["name"] for o in spec()["options"]["session"]}
        self.assertEqual(set(d3.session_options()) - names, set())

    def test_the_default_session_profile_is_the_documented_24gb_one(self):
        # The spec says: "use 4 for a 24 GB profile".
        self.assertEqual(d3.session_options()["cpu_expert_layers"], 4)

    def test_the_family_matches_the_spec(self):
        self.assertEqual(d3.FAMILY, spec()["family"])

    def test_the_task_is_a_spec_task(self):
        self.assertIn(d3.TASK_CLONE, spec()["tasks"])

    def test_the_cli_spelling_of_clone_is_recorded(self):
        # The model spec says "clone"; the CLI's --task enum says "clon".
        self.assertEqual(d3.CLI_TASK["clone"], "clon")


class EngineRequestTests(unittest.TestCase):
    def test_documented_positioned_cues_reach_actual_request_text(self):
        self.assertTrue(hasattr(sr, "PerformanceCue"), "position/span cue metadata is missing")
        text = "Árvíz jön."
        digest = hashlib.sha256(text.encode()).hexdigest()
        cue = sr.PerformanceCue("quiet", "span", "whisper", 6, digest, 9)
        request = sample(text=text, cues=(cue,))
        self.assertEqual(d3.to_engine_request(request)["text"], "Árvíz <whisper>jön</whisper>.")
        self.assertNotIn("cues", d3.to_engine_request(request))

    def test_unsupported_scoped_or_point_syntax_is_rejected_by_engine_binding(self):
        self.assertTrue(hasattr(sr, "PerformanceCue"), "position/span cue metadata is missing")
        text = "Árvíz jön."
        digest = hashlib.sha256(text.encode()).hexdigest()
        for kind, tag, end in (("point", "break", None), ("span", "singing", 9),
                               ("span", "phoneme", 9), ("point", "ipa", None)):
            with self.subTest(kind=kind, tag=tag):
                cue = sr.PerformanceCue("unknown", kind, tag, 6, digest, end)
                request = sample(text=text, cues=(cue,))
                with self.assertRaisesRegex(ValueError, "unsupported"):
                    d3.to_engine_request(request)
                with self.assertRaisesRegex(ValueError, "unsupported"):
                    d3.to_sequence([request])

    def test_positioned_cues_keep_sequences_balanced_across_sentence_chunks(self):
        self.assertTrue(hasattr(sr, "PerformanceCue"), "position/span cue metadata is missing")
        text = "Első mondat. Második mondat. Vége."
        cue = sr.PerformanceCue("quiet", "span", "whisper", 0,
                                hashlib.sha256(text.encode()).hexdigest(), text.index(" Vége"))
        request = sample(text=text, cues=(cue,), chunk_chars=10)
        sequence = d3.to_sequence([request])
        self.assertEqual(len(sequence), 2)
        self.assertEqual(sequence[0]["text"], "<whisper>Első mondat. Második mondat.</whisper>")
        self.assertEqual(sequence[1]["text"], "Vége.")

    def test_malformed_cue_tag_is_a_validation_error_not_an_unhashable_crash(self):
        text = "Árvíz jön."
        cue = sr.PerformanceCue("bad", "point", {"ssml": "break"}, 6,
                                hashlib.sha256(text.encode()).hexdigest())
        with self.assertRaises(ValueError):
            d3.to_engine_request(sample(text=text, cues=(cue,)))

    def test_foreign_cue_object_cannot_bypass_structured_metadata_validation(self):
        with self.assertRaises(ValueError):
            d3.to_engine_request(sample(cues=(SimpleNamespace(kind="point"),)))

    def test_the_engine_receives_the_composed_prompt(self):
        request = sample(style="[mocking]", tags="[angry]", language="hu")
        self.assertEqual(d3.to_engine_request(request)["text"], request.prompt)

    def test_a_request_without_references_uses_plain_tts(self):
        self.assertEqual(d3.to_engine_request(sample())["task"], "tts")

    def test_a_request_with_references_uses_cloning(self):
        request = sample(references=(sr.Reference("ref/a.wav", "szöveg"),))
        self.assertEqual(d3.to_engine_request(request)["task"], "clon")

    def test_references_are_a_json_string_not_a_nested_array(self):
        # The spec declares multi_reference_cond as type "string".
        request = sample(references=(sr.Reference("ref/a.wav", "szöveg"),))
        value = d3.to_engine_request(request)["multi_reference_cond"]
        self.assertIsInstance(value, str)
        self.assertEqual(json.loads(value),
                         [{"text": "szöveg", "audio_path": "ref/a.wav"}])

    def test_reference_order_is_preserved(self):
        refs = tuple(sr.Reference(f"ref/{i}.wav", f"t{i}") for i in range(3))
        value = d3.to_engine_request(sample(references=refs))
        self.assertEqual([r["text"] for r in json.loads(value["multi_reference_cond"])],
                         ["t0", "t1", "t2"])

    def test_the_output_path_travels_with_the_request(self):
        self.assertEqual(d3.to_engine_request(sample())["output_path"],
                         "out/scout/SCOUT-0001.wav")

    def test_an_unset_seed_is_omitted_rather_than_invented(self):
        self.assertNotIn("seed", d3.to_engine_request(sample()))

    def test_a_chosen_seed_is_sent(self):
        request = sample(sampling=sr.Sampling(seed=11))
        self.assertEqual(d3.to_engine_request(request)["seed"], 11)

    def test_sampling_defaults_come_from_the_spec(self):
        payload = d3.to_engine_request(sample())
        self.assertEqual(payload["temperature"], 1.0)
        self.assertEqual(payload["top_p"], 0.9)
        self.assertEqual(payload["top_k"], 30)

    def test_no_engine_chunk_size_is_sent_while_we_do_not_chunk(self):
        self.assertNotIn("text_chunk_size", d3.to_engine_request(sample()))

    def test_extra_overrides_reach_the_engine(self):
        payload = d3.to_engine_request(sample(),
                                       extra={"text_chunk_size": 120})
        self.assertEqual(payload["text_chunk_size"], 120)

    def test_the_builder_refuses_an_invalid_request(self):
        with self.assertRaises(ValueError):
            d3.to_engine_request(sample(text=""))


class SequenceTests(unittest.TestCase):
    def test_a_sequence_holds_one_entry_per_request(self):
        payload = d3.to_sequence([sample(), sample(line_id="SCOUT-0002",
                                                    output_path="out/scout/SCOUT-0002.wav")])
        self.assertEqual([p["output_path"] for p in payload],
                         ["out/scout/SCOUT-0001.wav",
                          "out/scout/SCOUT-0002.wav"])

    def test_a_sequence_is_json_serialisable_and_stable(self):
        requests = [sample(), sample(line_id="SCOUT-0002",
                                     output_path="out/scout/SCOUT-0002.wav")]
        once = d3.sequence_json(requests)
        twice = d3.sequence_json(requests)
        self.assertEqual(once, twice)
        self.assertEqual(len(json.loads(once)), 2)

    def test_a_chunked_line_becomes_several_requests(self):
        request = sample(text="Egy. Kettő. Három.", chunk_chars=8)
        payload = d3.to_sequence([request])
        self.assertEqual([p["text"] for p in payload],
                         ["Egy.", "Kettő.", "Három."])
        self.assertEqual(payload[0]["output_path"], "out/scout/SCOUT-0001.wav")
        self.assertEqual(payload[1]["output_path"],
                         "out/scout/SCOUT-0001.part2.wav")
        self.assertEqual(payload[2]["output_path"],
                         "out/scout/SCOUT-0001.part3.wav")

    def test_an_invalid_request_in_a_sequence_stops_the_whole_sequence(self):
        with self.assertRaises(ValueError):
            d3.to_sequence([sample(), sample(text="")])


class ArgvTests(unittest.TestCase):
    def test_argv_is_a_list_and_never_a_shell_string(self):
        argv = d3.argv(CLI, "model.gguf", "seq.json")
        self.assertIsInstance(argv, list)
        self.assertTrue(all(" " not in part for part in argv))

    def test_argv_names_the_model_the_sequence_and_the_backend(self):
        argv = d3.argv(CLI, "model.gguf", "seq.json", backend="cuda", device=0)
        self.assertEqual(argv[argv.index("--model") + 1], "model.gguf")
        self.assertEqual(argv[argv.index("--request-sequence") + 1], "seq.json")
        self.assertEqual(argv[argv.index("--backend") + 1], "cuda")
        self.assertEqual(argv[argv.index("--device") + 1], "0")

    def test_argv_names_the_family(self):
        argv = d3.argv(CLI, "model.gguf", "seq.json")
        self.assertEqual(argv[argv.index("--family") + 1], "fish_drama3")

    def test_a_shared_task_is_named_once(self):
        argv = d3.argv(CLI, "model.gguf", "seq.json", task="clon")
        self.assertEqual(argv[argv.index("--task") + 1], "clon")

    def test_no_task_flag_when_the_requests_disagree(self):
        self.assertNotIn("--task", d3.argv(CLI, "model.gguf", "seq.json"))

    def test_the_loader_path_is_set_for_the_bundled_cuda_runtime(self):
        # Without this the binary dies with "libcudart.so.12: cannot open".
        env = d3.env(RUNTIME)
        self.assertEqual(env["LD_LIBRARY_PATH"], str(RUNTIME))

    def test_the_loader_path_keeps_an_existing_value(self):
        env = d3.env(RUNTIME, base_env={"LD_LIBRARY_PATH": "/opt/lib"})
        self.assertEqual(env["LD_LIBRARY_PATH"], f"{RUNTIME}:/opt/lib")


class CorpusSequenceTests(unittest.TestCase):
    def test_one_corpus_speaker_builds_into_one_sequence(self):
        import csv
        path = ROOT / "translation" / "spy.tsv"
        requests = []
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle, delimiter="\t"):
                requests.append(sr.Request(
                    line_id=row["id"], text=row["hungarian"],
                    output_path=f"output/spy/{row['id']}.wav",
                    tags=row["tags"], language="hu"))
        payload = d3.to_sequence(requests)
        self.assertEqual(len(payload), len(requests))
        self.assertEqual({p["task"] for p in payload}, {"tts"})


if __name__ == "__main__":
    unittest.main()
