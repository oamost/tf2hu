"""Tests for the engine-neutral synthesis request.

The request builder is the one piece of T6.2 that does not depend on the
feasibility spike: it states *what* to synthesise, and the spike decides *how*
the engine should be driven.  So these tests are about the contract that must
hold no matter which numbers the spike returns — the composed prompt, the
deterministic serialisation, and the refusals.
"""

import csv
import json
import unittest
from pathlib import Path

from pipeline import synthesis_request as sr

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "translation"


def sample(**overrides):
    fields = dict(
        line_id="SCOUT-0001",
        text="Ez itt a képviselőm.",
        output_path="out/scout/SCOUT-0001.wav",
    )
    fields.update(overrides)
    return sr.Request(**fields)


class PromptTests(unittest.TestCase):
    def test_order_is_style_tags_text_hint(self):
        request = sample(style="[Hungarian with a subtle French accent]",
                         tags="[mocking]", language="hu")
        self.assertEqual(
            request.prompt,
            "[Hungarian with a subtle French accent] [mocking] "
            "Ez itt a képviselőm. [language: hu]")

    def test_empty_style_and_tags_leave_only_text_and_hint(self):
        request = sample(language="hu")
        self.assertEqual(request.prompt, "Ez itt a képviselőm. [language: hu]")

    def test_no_language_hint_when_language_is_empty(self):
        self.assertEqual(sample().prompt, "Ez itt a képviselőm.")

    def test_whitespace_is_normalised_at_the_edges_only(self):
        request = sample(text="  Ez itt a képviselőm.  ", style=" [mocking] ",
                         tags="  ")
        self.assertEqual(request.prompt, "[mocking] Ez itt a képviselőm.")


class ProblemTests(unittest.TestCase):
    def assertProblem(self, request, needle):
        problems = request.problems()
        self.assertTrue(any(needle in p for p in problems),
                        f"expected {needle!r} in {problems}")

    def test_a_plain_request_is_clean(self):
        self.assertEqual(sample().problems(), [])

    def test_empty_text_is_refused(self):
        self.assertProblem(sample(text="   "), "empty text")

    def test_empty_line_id_is_refused(self):
        self.assertProblem(sample(line_id=""), "empty line id")

    def test_output_must_be_a_wav_path(self):
        self.assertProblem(sample(output_path="out/scout/SCOUT-0001.mp3"),
                           "must end with .wav")

    def test_bracketed_word_in_the_hungarian_is_refused(self):
        # drama3_tags.RULES: square brackets are control syntax, never dialogue.
        self.assertProblem(sample(text="Ez [mocking] a képviselőm."),
                           "square bracket")

    def test_style_must_be_bracketed(self):
        self.assertProblem(sample(style="Hungarian with a French accent"),
                           "style must be bracketed")

    def test_unclosed_scoped_tag_is_refused(self):
        self.assertProblem(sample(text="Ez <emphasis>itt a képviselőm."),
                           "unclosed scoped tag")

    def test_speaker_tag_range_follows_the_model_spec(self):
        # The spec says speaker tags 0..15 select voices.
        self.assertEqual(sample(speaker_tag=15).problems(), [])
        self.assertProblem(sample(speaker_tag=16), "speaker tag")
        self.assertProblem(sample(speaker_tag=-1), "speaker tag")

    def test_sampling_bounds(self):
        self.assertProblem(sample(sampling=sr.Sampling(temperature=-0.1)),
                           "temperature")
        self.assertProblem(sample(sampling=sr.Sampling(top_p=1.1)), "top_p")
        self.assertProblem(sample(sampling=sr.Sampling(top_k=0)), "top_k")
        self.assertProblem(sample(sampling=sr.Sampling(max_tokens=0)),
                           "max_tokens")
        self.assertProblem(sample(sampling=sr.Sampling(seed=-1)), "seed")

    def test_reference_needs_a_transcript(self):
        self.assertProblem(
            sample(references=(sr.Reference("ref/a.wav", ""),)),
            "reference transcript")

    def test_reference_needs_audio(self):
        self.assertProblem(
            sample(references=(sr.Reference("", "szöveg"),)), "reference audio")

    def test_at_most_sixteen_references(self):
        refs = tuple(sr.Reference(f"ref/{i}.wav", "szöveg") for i in range(17))
        self.assertProblem(sample(references=refs), "more than 16 references")

    def test_chunk_size_must_not_be_negative(self):
        self.assertProblem(sample(chunk_chars=-1), "chunk_chars")


class ReferenceTests(unittest.TestCase):
    def test_limit_keeps_the_leading_references_in_order(self):
        refs = tuple(sr.Reference(f"ref/{i}.wav", "szöveg") for i in range(5))
        self.assertEqual([r.audio_path for r in sr.limit_references(refs, 3)],
                         ["ref/0.wav", "ref/1.wav", "ref/2.wav"])

    def test_limit_of_zero_means_no_limit(self):
        refs = tuple(sr.Reference(f"ref/{i}.wav", "szöveg") for i in range(5))
        self.assertEqual(sr.limit_references(refs, 0), refs)

    def test_limit_larger_than_the_set_returns_the_set(self):
        refs = (sr.Reference("ref/a.wav", "szöveg"),)
        self.assertEqual(sr.limit_references(refs, 9), refs)


class ChunkingTests(unittest.TestCase):
    LONG = ("Első mondat. Második mondat! Harmadik mondat? "
            "Negyedik mondat, ami hosszabb egy kicsit.")

    def test_chunk_size_zero_means_one_request_for_the_whole_line(self):
        request = sample(text=self.LONG, chunk_chars=0)
        self.assertEqual(request.chunks(), (request.prompt,))

    def test_a_short_line_is_never_split(self):
        request = sample(text="Rövid.", chunk_chars=200)
        self.assertEqual(request.chunks(), (request.prompt,))

    def test_splitting_preserves_the_words_in_order(self):
        request = sample(text=self.LONG, chunk_chars=40, language="hu")
        chunks = request.chunks()
        self.assertGreater(len(chunks), 1)
        spoken = " ".join(c.replace(" [language: hu]", "") for c in chunks)
        self.assertEqual(spoken, self.LONG)

    def test_every_chunk_carries_style_tags_and_hint(self):
        request = sample(text=self.LONG, chunk_chars=40, style="[mocking]",
                         tags="[angry]", language="hu")
        for chunk in request.chunks():
            self.assertTrue(chunk.startswith("[mocking] [angry] "), chunk)
            self.assertTrue(chunk.endswith(" [language: hu]"), chunk)

    def test_splitting_happens_at_sentence_boundaries(self):
        request = sample(text="Egy. Kettő. Három.", chunk_chars=8)
        self.assertEqual(request.chunks(), ("Egy.", "Kettő.", "Három."))

    def test_a_sentence_longer_than_the_budget_is_split_at_spaces(self):
        request = sample(text="aa bb cc dd ee", chunk_chars=5)
        self.assertEqual(request.chunks(), ("aa bb", "cc dd", "ee"))

    def test_a_scoped_tag_is_never_split_across_chunks(self):
        text = "Szia <emphasis>szia szia szia</emphasis> barátom."
        request = sample(text=text, chunk_chars=10)
        for chunk in request.chunks():
            self.assertEqual(chunk.count("<emphasis>"), chunk.count("</emphasis>"),
                             chunk)

    def test_chunking_is_deterministic(self):
        first = sample(text=self.LONG, chunk_chars=40).chunks()
        second = sample(text=self.LONG, chunk_chars=40).chunks()
        self.assertEqual(first, second)


class SerialisationTests(unittest.TestCase):
    def test_canonical_json_is_stable_and_readable(self):
        request = sample(language="hu", tags="[mocking]")
        once = sr.to_canonical_json(request)
        twice = sr.to_canonical_json(request)
        self.assertEqual(once, twice)
        self.assertEqual(json.loads(once)["line_id"], "SCOUT-0001")
        self.assertIn("képviselőm", once)  # not escaped to \uXXXX

    def test_canonical_json_is_key_sorted(self):
        payload = json.loads(sr.to_canonical_json(sample()))
        self.assertEqual(list(payload), sorted(payload))

    def test_dict_carries_everything_the_engine_needs(self):
        request = sample(
            style="[mocking]", tags="[angry]", language="hu",
            references=(sr.Reference("ref/a.wav", "szöveg"),),
            sampling=sr.Sampling(seed=7), speaker_tag=3)
        payload = sr.to_dict(request)
        self.assertEqual(payload["prompt"], request.prompt)
        self.assertEqual(payload["references"],
                         [{"audio_path": "ref/a.wav", "text": "szöveg"}])
        self.assertEqual(payload["sampling"]["seed"], 7)
        self.assertEqual(payload["speaker_tag"], 3)

    def test_reference_order_survives_serialisation(self):
        refs = tuple(sr.Reference(f"ref/{i}.wav", f"t{i}") for i in range(3))
        payload = json.loads(sr.to_canonical_json(sample(references=refs)))
        self.assertEqual([r["text"] for r in payload["references"]],
                         ["t0", "t1", "t2"])


class CorpusTests(unittest.TestCase):
    """The builder must accept every real line, or it is not finished."""

    def test_every_corpus_line_builds_without_a_problem(self):
        checked = 0
        for path in sorted(CORPUS.glob("*.tsv")):
            speaker = path.stem
            with path.open(encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle, delimiter="\t"):
                    request = sr.Request(
                        line_id=row["id"],
                        text=row["hungarian"],
                        output_path=f"output/{speaker}/{row['id']}.wav",
                        tags=row["tags"],
                        language="hu")
                    with self.subTest(id=row["id"]):
                        self.assertEqual(request.problems(), [])
                    checked += 1
        self.assertEqual(checked, 12006)


if __name__ == "__main__":
    unittest.main()
