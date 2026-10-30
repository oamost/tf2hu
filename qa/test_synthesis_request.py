"""Tests for the engine-neutral synthesis request.

The request builder is the one piece of T6.2 that does not depend on the
feasibility spike: it states *what* to synthesise, and the spike decides *how*
the engine should be driven.  So these tests are about the contract that must
hold no matter which numbers the spike returns — the composed prompt, the
deterministic serialisation, and the refusals.
"""

import csv
import hashlib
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


class PositionedCueTests(unittest.TestCase):
    def cue(self, text, *, cue_id="cue1", kind="point", tag="sighs", start=5, end=None,
            text_sha256=None):
        self.assertTrue(hasattr(sr, "PerformanceCue"), "position/span cue metadata is missing")
        return sr.PerformanceCue(cue_id, kind, tag, start,
                                 text_sha256 or hashlib.sha256(text.encode("utf-8")).hexdigest(), end)

    def test_points_and_spans_use_original_unicode_offsets_without_editing_text(self):
        text = "Árvíz jön."
        cues = (self.cue(text), self.cue(text, cue_id="quiet", kind="span",
                                       tag="whisper", start=6, end=9))
        request = sample(text=text, cues=cues, language="hu")
        self.assertEqual(request.text, text)
        self.assertEqual(request.problems(), [])
        self.assertEqual(request.prompt, "Árvíz[sighs] <whisper>jön</whisper>. [language: hu]")

    def test_stale_text_hash_and_invalid_unicode_offsets_fail_closed(self):
        text = "Árvíz jön."
        invalid = [self.cue(text, text_sha256="0" * 64), self.cue(text, start=-1),
                   self.cue(text, start=True), self.cue(text, start=50),
                   self.cue(text, kind="span", tag="whisper", start=6, end=6),
                   self.cue(text, kind="span", tag="whisper", start=6, end=20),
                   self.cue(text, kind="span", tag="whisper", start=6, end=8.5),
                   self.cue(text, end=8), self.cue(text, tag="<break time='5s'>")]
        for cue in invalid:
            with self.subTest(cue=cue):
                request = sample(text=text, cues=(cue,))
                self.assertTrue(request.problems())
                with self.assertRaises(ValueError):
                    _ = request.prompt

    def test_duplicate_ids_positions_and_crossing_scopes_are_rejected(self):
        text = "Árvíz jön."
        cases = [
            (self.cue(text), self.cue(text, start=6)),
            (self.cue(text), self.cue(text, cue_id="another")),
            (self.cue(text, kind="span", tag="slow", start=0, end=8),
             self.cue(text, cue_id="second", kind="span", tag="whisper", start=6, end=9)),
        ]
        for cues in cases:
            with self.subTest(cues=cues):
                self.assertTrue(sample(text=text, cues=cues).problems())

    def test_canonical_request_binds_exact_text_and_full_cue_metadata(self):
        text = " Árvíz jön. "
        cue = self.cue(text, start=6)
        request = sample(text=text, cues=(cue,))
        canonical = json.loads(sr.to_canonical_json(request))
        self.assertEqual(canonical["text"], text)
        self.assertEqual(canonical["cues"], [{"cue_id": "cue1", "kind": "point", "tag": "sighs",
                                             "start": 6, "end": None,
                                             "text_sha256": hashlib.sha256(text.encode()).hexdigest()}])
        changed = sample(text=text, cues=(self.cue(text, start=1),))
        self.assertNotEqual(sr.to_canonical_json(request), sr.to_canonical_json(changed))

    def test_span_crossing_sentence_boundary_is_never_split_across_requests(self):
        text = "Első mondat. Második mondat. Vége."
        end = text.index(" Vége")
        cue = self.cue(text, kind="span", tag="whisper", start=0, end=end)
        request = sample(text=text, cues=(cue,), chunk_chars=10, language="hu")
        self.assertEqual(request.chunks(),
                         ("<whisper>Első mondat. Második mondat.</whisper> [language: hu]",
                          "Vége. [language: hu]"))

    def test_multiword_event_and_style_survive_application_chunking(self):
        text = "Első. Második."
        cue = self.cue(text, tag="clears throat", start=6)
        request = sample(text=text, cues=(cue,), chunk_chars=6,
                         style="[calm]", language="hu")
        chunks = request.chunks()
        self.assertEqual(sum(chunk.count("[clears throat]") for chunk in chunks), 1)
        self.assertTrue(all(chunk.startswith("[calm] ") and chunk.endswith("[language: hu]")
                            for chunk in chunks))
        self.assertFalse(any("[clears " in chunk and "[clears throat]" not in chunk for chunk in chunks))

    def test_structured_cues_cannot_anchor_inside_existing_inline_control_markup(self):
        text = "<whisper>Árvíz</whisper> jön."
        self.assertTrue(sample(text=text, cues=(self.cue(text),)).problems())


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

    def test_documented_tag_inlined_in_the_text_is_accepted(self):
        # Authored tts_text inlines documented performance tags into the text.
        self.assertEqual(sample(text="Ez [mocking] a képviselőm.").problems(), [])

    def test_undocumented_bracketed_word_in_the_text_is_refused(self):
        # drama3_tags.RULES: square brackets are control syntax, never dialogue.
        self.assertProblem(sample(text="Ez [hello] a képviselőm."),
                           "undocumented bracket")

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

    def test_engine_speaker_slots_in_the_text_are_accepted(self):
        # Mann-brothers shared lines: <name> markers become engine slots.
        text = ("<|speaker:0|> [worried] Varázslatok! "
                "<|speaker:1|> [worried] Ne szedjék fel!")
        self.assertEqual(sample(text=text).problems(), [])

    def test_engine_speaker_slot_outside_the_spec_is_refused(self):
        self.assertProblem(sample(text="<|speaker:16|> Szia."),
                           "speaker slot")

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
        # Build exactly the way production does: tts_text (tags inlined,
        # mann_brothers markers as engine slots), else the legacy columns.
        from mapping.reference_set import mann_brothers_text
        checked = 0
        for path in sorted(CORPUS.glob("*.tsv")):
            speaker = path.stem
            with path.open(encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle, delimiter="\t"):
                    tts_text = (row.get("tts_text") or "").strip()
                    if tts_text:
                        text = tts_text
                        tags = ""
                        if speaker == "mann_brothers":
                            text = mann_brothers_text(text)
                    else:
                        text, tags = row["hungarian"], row["tags"]
                    request = sr.Request(
                        line_id=row["id"],
                        text=text,
                        output_path=f"output/{speaker}/{row['id']}.wav",
                        tags=tags,
                        language="hu")
                    with self.subTest(id=row["id"]):
                        self.assertEqual(request.problems(), [])
                    checked += 1
        self.assertEqual(checked, 12006)


if __name__ == "__main__":
    unittest.main()
