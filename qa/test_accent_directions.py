"""Tests for the accent direction layer.

The layer exists to answer a question about the *voice*, and the corpus is
frozen, so most of these tests are about restraint: the table must cover every
speaker exactly once, only the right speakers may be accented, and composing a
line must never change it and must never touch `translation/`.
"""

import csv
import hashlib
import unittest
from pathlib import Path
from unittest import mock

from qa import accent_directions as accents
from qa.verify_translation import DOCUMENTED

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "translation"


def corpus_digest() -> str:
    """One digest over every corpus file, order-independent of the filesystem."""
    digest = hashlib.sha256()
    for path in sorted(CORPUS.glob("*.tsv")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


class TaxonomyTests(unittest.TestCase):
    def test_every_corpus_speaker_is_decided_exactly_once(self):
        on_disk = accents.corpus_speakers()
        self.assertEqual(len(on_disk), 18)
        self.assertEqual(sorted(accents.ACCENTS), on_disk)

    def test_accented_speakers_are_the_foreigners_only(self):
        accented = sorted(name for name, accent in accents.ACCENTS.items()
                          if accent.prefix)
        self.assertEqual(accented, ["demoman", "heavy", "medic", "spy"])

    def test_regional_english_speakers_get_no_accent(self):
        for name in ("sniper", "engineer", "scout", "soldier",
                     "administrator", "wheatley"):
            with self.subTest(speaker=name):
                self.assertEqual(accents.ACCENTS[name].group, accents.REGIONAL)
                self.assertIsNone(accents.ACCENTS[name].prefix)

    def test_no_prefix_speakers_get_none(self):
        for name in ("pyro", "merasmus", "bombinomicon", "blutarch",
                     "redmond", "mann_brothers", "pauling", "bot_worker"):
            with self.subTest(speaker=name):
                self.assertEqual(accents.ACCENTS[name].group, accents.NONE)
                self.assertIsNone(accents.ACCENTS[name].prefix)

    def test_only_demoman_is_provisional(self):
        provisional = [name for name, accent in accents.ACCENTS.items()
                       if accent.confidence == "provisional"]
        self.assertEqual(provisional, ["demoman"])

    def test_every_decision_states_a_reason(self):
        for name, accent in accents.ACCENTS.items():
            with self.subTest(speaker=name):
                self.assertGreater(len(accent.why), 40)


class PrefixTests(unittest.TestCase):
    def test_prefixes_are_well_formed_and_short(self):
        for name, accent in accents.ACCENTS.items():
            if not accent.prefix:
                continue
            with self.subTest(speaker=name):
                self.assertTrue(accent.prefix.startswith("["))
                self.assertTrue(accent.prefix.endswith("]"))
                body = accent.prefix[1:-1]
                self.assertNotIn("[", body)
                self.assertNotIn("]", body)
                self.assertNotIn("\n", body)
                self.assertNotIn("\t", body)
                self.assertLessEqual(len(body.split()), accents.MAX_PREFIX_WORDS)

    def test_no_prefix_collides_with_a_performance_tag(self):
        for accent in accents.ACCENTS.values():
            if accent.prefix:
                self.assertNotIn(accent.prefix.lower(), DOCUMENTED)

    def test_prefix_names_the_accent_and_the_language(self):
        for name, accent in accents.ACCENTS.items():
            if not accent.prefix:
                continue
            with self.subTest(speaker=name):
                self.assertIn("Hungarian", accent.prefix)
                self.assertIn("accent", accent.prefix)

    def test_prefix_lookup_rejects_an_unknown_speaker(self):
        with self.assertRaises(KeyError):
            accents.prefix_for("saxton_hale")


class ComposeTests(unittest.TestCase):
    def test_composition_order_is_prefix_tags_text_hint(self):
        line = accents.compose("heavy", "Tűz van!", "[angry]")
        self.assertEqual(
            line,
            "[Hungarian with a subtle Russian accent] [angry] Tűz van! "
            "[language: hu]")

    def test_hungarian_survives_byte_for_byte(self):
        for path in sorted(CORPUS.glob("*.tsv")):
            speaker = path.stem
            with path.open(encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle, delimiter="\t"):
                    line = accents.compose(speaker, row["hungarian"], row["tags"],
                                           row["id"])
                    with self.subTest(speaker=speaker, id=row["id"]):
                        self.assertEqual(line.count(row["hungarian"]), 1)
                        self.assertTrue(line.endswith(accents.LANGUAGE_HINT))

    def test_the_request_builder_reproduces_this_composition_exactly(self):
        # The accent A/B must measure the string that actually ships.  The
        # builder is the thing that hands a line to the engine, so if its
        # prompt ever drifts from `compose`, the experiment measures a
        # different line than production speaks.
        from pipeline.synthesis_request import Request
        for path in sorted(CORPUS.glob("*.tsv")):
            speaker = path.stem
            with path.open(encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle, delimiter="\t"):
                    prefix = accents.prefix_for(speaker, row["id"])
                    request = Request(
                        line_id=row["id"],
                        text=row["hungarian"],
                        output_path=f"output/{speaker}/{row['id']}.wav",
                        style=prefix or "",
                        tags=row["tags"],
                        language="hu")
                    with self.subTest(speaker=speaker, id=row["id"]):
                        self.assertEqual(
                            request.prompt,
                            accents.compose(speaker, row["hungarian"],
                                            row["tags"], row["id"]))
                        if (speaker, row["id"]) in accents.EXCEPTIONS:
                            self.assertEqual(
                                request.prompt,
                                accents.compose_baseline(
                                    speaker, row["hungarian"], row["tags"],
                                    row["id"]))

    def test_language_hint_appears_exactly_once(self):
        for speaker in accents.ACCENTS:
            line = accents.compose(speaker, "Szia.", "")
            self.assertEqual(line.count(accents.LANGUAGE_HINT), 1)

    def test_no_tags_still_composes(self):
        self.assertEqual(accents.compose("pyro", "Hmm."),
                         "Hmm. [language: hu]")

    def test_baseline_differs_only_by_the_prefix(self):
        for speaker in accents.ACCENTS:
            treatment = accents.compose(speaker, "Szia, katona.", "[mocking]")
            baseline = accents.compose_baseline(speaker, "Szia, katona.", "[mocking]")
            prefix = accents.prefix_for(speaker)
            if prefix:
                with self.subTest(speaker=speaker):
                    self.assertEqual(treatment, f"{prefix} {baseline}")
            else:
                self.assertEqual(treatment, baseline)

    def test_empty_hungarian_is_rejected(self):
        for composer in (accents.compose, accents.compose_baseline):
            with self.subTest(composer=composer.__name__):
                with self.assertRaises(ValueError):
                    composer("medic", "   ")

    def test_imitation_lines_drop_the_prefix(self):
        # The Spy quoting the Scout is the only voice change in the corpus.
        for line_id in ("SPY-0180", "SPY-0448"):
            with self.subTest(id=line_id):
                self.assertIsNone(accents.prefix_for("spy", line_id))
                self.assertEqual(
                    accents.compose("spy", "Szia.", "[mocking]", line_id),
                    accents.compose_baseline("spy", "Szia.", "[mocking]", line_id))
                self.assertNotIn("accent",
                                 accents.compose("spy", "Szia.", "", line_id))

    def test_ordinary_spy_lines_keep_the_prefix(self):
        self.assertIsNotNone(accents.prefix_for("spy", "SPY-0001"))

    def test_composing_the_whole_corpus_does_not_write_anything(self):
        before = corpus_digest()
        total = 0
        for path in sorted(CORPUS.glob("*.tsv")):
            speaker = path.stem
            with path.open(encoding="utf-8", newline="") as handle:
                for row in csv.DictReader(handle, delimiter="\t"):
                    accents.compose(speaker, row["hungarian"], row["tags"])
                    total += 1
        self.assertEqual(total, 12006)
        self.assertEqual(corpus_digest(), before)


class NoIntegrationTests(unittest.TestCase):
    def test_no_accent_wording_reaches_the_corpus(self):
        self.assertEqual(accents.corpus_leaks(), [])

    def test_language_hint_is_not_in_the_corpus(self):
        for path in sorted(CORPUS.glob("*.tsv")):
            text = path.read_text(encoding="utf-8")
            with self.subTest(corpus=path.name):
                self.assertNotIn("language:", text)
                self.assertNotIn("accent", text.lower())


class AuditTests(unittest.TestCase):
    def test_the_real_table_passes(self):
        self.assertEqual(accents.audit(), [])

    def test_a_regional_speaker_with_a_prefix_is_caught(self):
        broken = dict(accents.ACCENTS)
        broken["sniper"] = accents.Accent(
            accents.REGIONAL, "[Hungarian with a subtle Australian accent]",
            "none", "wrong")
        with mock.patch.dict(accents.ACCENTS, broken, clear=True):
            problems = accents.audit()
        self.assertTrue(any("must not carry a prefix" in p for p in problems))

    def test_a_foreigner_without_a_prefix_is_caught(self):
        broken = dict(accents.ACCENTS)
        broken["heavy"] = accents.Accent(accents.FOREIGN, None, "high", "wrong")
        with mock.patch.dict(accents.ACCENTS, broken, clear=True):
            problems = accents.audit()
        self.assertTrue(any("foreign group without a prefix" in p for p in problems))

    def test_a_nested_bracket_is_caught(self):
        broken = dict(accents.ACCENTS)
        broken["spy"] = accents.Accent(
            accents.FOREIGN, "[Hungarian [French] accent]", "high", "wrong")
        with mock.patch.dict(accents.ACCENTS, broken, clear=True):
            problems = accents.audit()
        self.assertTrue(any("malformed prefix" in p for p in problems))

    def test_a_missing_speaker_is_caught(self):
        broken = {name: accent for name, accent in accents.ACCENTS.items()
                  if name != "pyro"}
        with mock.patch.dict(accents.ACCENTS, broken, clear=True):
            problems = accents.audit()
        self.assertTrue(any("corpus exists but has no accent decision" in p
                            for p in problems))

    def test_an_overlong_prefix_is_caught(self):
        broken = dict(accents.ACCENTS)
        broken["medic"] = accents.Accent(
            accents.FOREIGN,
            "[Hungarian with a very noticeable and quite theatrical German accent]",
            "high", "wrong")
        with mock.patch.dict(accents.ACCENTS, broken, clear=True):
            problems = accents.audit()
        self.assertTrue(any("max" in p and "words" in p for p in problems))


    def test_the_exception_table_is_exactly_the_two_imitation_lines(self):
        self.assertEqual(sorted(accents.EXCEPTIONS),
                         [("spy", "SPY-0180"), ("spy", "SPY-0448")])

    def test_exception_for_a_missing_line_is_caught(self):
        with mock.patch.dict(accents.EXCEPTIONS,
                             {("spy", "SPY-9999"): "wrong"}, clear=True):
            problems = accents.audit()
        self.assertTrue(any("does not exist" in p for p in problems))

    def test_exception_for_an_unaccented_speaker_is_caught(self):
        with mock.patch.dict(accents.EXCEPTIONS,
                             {("pyro", "PYRO-0001"): "wrong"}, clear=True):
            problems = accents.audit()
        self.assertTrue(any("takes no accent" in p for p in problems))


class ManifestTests(unittest.TestCase):
    def test_manifest_covers_every_accented_speaker(self):
        trials = accents.experiment_manifest()
        speakers = {trial.speaker for trial in trials}
        self.assertEqual(speakers, {"medic", "heavy", "spy", "demoman"})
        self.assertEqual(len(trials), 40)

    def test_manifest_is_half_tagged_and_deterministic(self):
        first = accents.experiment_manifest()
        second = accents.experiment_manifest()
        self.assertEqual(first, second)
        for speaker in ("medic", "heavy", "spy", "demoman"):
            trials = [trial for trial in first if trial.speaker == speaker]
            with self.subTest(speaker=speaker):
                self.assertEqual(len(trials), 10)
                # Mixed corpora keep the 5 tagged / 5 plain split; a fully
                # tagged corpus (the revised spy) has no plain lines, so its
                # whole sample is tagged.
                plain = self._plain_line_count(speaker)
                expected_tagged = 5 if plain >= 5 else len(trials)
                self.assertEqual(sum(1 for t in trials if t.tags.strip()),
                                 expected_tagged)

    def _plain_line_count(self, speaker: str) -> int:
        path = Path("translation") / f"{speaker}.tsv"
        with path.open(encoding="utf-8", newline="") as handle:
            return sum(1 for row in csv.DictReader(handle, delimiter="\t")
                       if not row["tags"].strip())

    def test_manifest_arms_differ_only_by_the_prefix(self):
        for trial in accents.experiment_manifest():
            subtle = accents.experiment_prefix_for(
                trial.speaker, "subtle", trial.line_id)
            strong = accents.experiment_prefix_for(
                trial.speaker, "strong", trial.line_id)
            with self.subTest(id=trial.line_id):
                self.assertEqual(trial.baseline.partition("]")[0] + "]", subtle)
                self.assertEqual(trial.treatment.partition("]")[0] + "]", strong)
                self.assertEqual(trial.baseline.replace(subtle, "", 1),
                                 trial.treatment.replace(strong, "", 1))
                self.assertTrue(trial.baseline.endswith(accents.LANGUAGE_HINT))
                self.assertTrue(trial.treatment.endswith(accents.LANGUAGE_HINT))

    def test_experiment_prefix_is_explicit_and_production_stays_subtle(self):
        self.assertEqual(accents.experiment_prefix_for("heavy", "subtle"),
                         accents.prefix_for("heavy"))
        self.assertEqual(accents.experiment_prefix_for("heavy", "strong"),
                         "[Hungarian with a strong Russian accent]")
        for strength in ("neutral", "STRONG"):
            with self.assertRaises(ValueError):
                accents.experiment_prefix_for("heavy", strength)
        self.assertIsNone(accents.experiment_prefix_for("spy", "strong", "SPY-0180"))
        self.assertEqual(accents.prefix_for("heavy"),
                         "[Hungarian with a subtle Russian accent]")

    def test_manifest_lines_exist_in_the_corpus(self):
        ids = set()
        for path in sorted(CORPUS.glob("*.tsv")):
            with path.open(encoding="utf-8", newline="") as handle:
                ids.update(row["id"] for row in csv.DictReader(handle, delimiter="\t"))
        for trial in accents.experiment_manifest():
            self.assertIn(trial.line_id, ids)


if __name__ == "__main__":
    unittest.main()
