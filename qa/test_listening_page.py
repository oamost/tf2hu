"""Offline tests for the static listening page generator."""

from __future__ import annotations

import json
import re
from pathlib import Path
import tempfile
import unittest

from qa import listening_page


ROOT = Path(__file__).resolve().parents[1]


def sample_item(**overrides):
    item = {"id": "L1", "speaker": "unit", "kind": "question",
            "english_audio": str(ROOT / "input/sound/vo/announcer_alert.mp3"),
            "hungarian_audio": str(ROOT / "bin/staging/unit/L1.wav"),
            "english_text": "Alert!", "hungarian_text": "Riadó!"}
    item.update(overrides)
    return item


class ListeningPageTests(unittest.TestCase):
    def temp_dir(self):
        return tempfile.TemporaryDirectory(dir=ROOT / "bin/staging")

    def test_audio_paths_are_rewritten_relative_to_the_page(self):
        with self.temp_dir() as directory:
            page = Path(directory) / "listen.html"
            text = listening_page.build_html([sample_item()], title="T",
                                             base_dir=page.parent)
        self.assertIn('src="../../../input/sound/vo/announcer_alert.mp3"', text)
        self.assertIn('src="../unit/L1.wav"', text)

    def test_text_and_attributes_are_escaped(self):
        item = sample_item(id='L"1', hungarian_text="<script>alert(1)</script> & kész")
        text = listening_page.build_html([item], title="T", base_dir=ROOT)
        self.assertNotIn("<script>alert(1)</script>", text)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &amp; kész", text)
        self.assertIn('data-id="L&quot;1"', text)

    def test_each_item_yields_one_pair_of_players(self):
        items = [sample_item(id="L1"), sample_item(id="L2", speaker="other")]
        text = listening_page.build_html(items, title="T", base_dir=ROOT)
        self.assertEqual(text.count("<audio "), 4)
        self.assertEqual(text.count('class="line"'), 2)

    def test_pair_plays_hungarian_before_the_original_english(self):
        text = listening_page.build_html([sample_item()], title="T", base_dir=ROOT)
        self.assertLess(text.index('<label>HU</label>'), text.index('<label>EN</label>'))

    def test_optional_notes_are_escaped_on_pair_and_comparison_cards(self):
        notes = 'model <script>alert("x")</script> & pretrained 40ep'
        items = [sample_item(notes=notes),
                 {"id": "C1", "clips": [{"audio": "one.wav"}], "notes": notes}]
        text = listening_page.build_html(items, title="T", base_dir=ROOT)
        self.assertEqual(text.count('class="item-notes"'), 2)
        self.assertEqual(text.count('<small>model &lt;script&gt;alert(&quot;x&quot;)'
                                    '&lt;/script&gt; &amp; pretrained 40ep</small>'), 2)
        self.assertNotIn(notes, text)
        self.assertNotIn('class="model-summary"', text)
        self.assertEqual(text.count('class="note" type="text"'), 2)

    def test_identity_score_is_shown_against_its_own_ceiling(self):
        item = sample_item(identity_score=0.341, identity_ceiling=0.317,
                           identity_ratio=1.0757)
        text = listening_page.build_html([item], title="T", base_dir=ROOT)
        self.assertEqual(text.count('class="identity"'), 1)
        self.assertIn("0.341 / 0.317", text)
        self.assertIn("108% of ceiling", text)

    def test_identity_block_is_absent_when_the_take_is_unscored(self):
        text = listening_page.build_html([sample_item()], title="T", base_dir=ROOT)
        self.assertNotIn('class="identity"', text)

    def test_non_numeric_identity_values_are_not_rendered_as_markup(self):
        item = sample_item(identity_score="<b>0.3</b>", identity_ceiling="n/a")
        text = listening_page.build_html([item], title="T", base_dir=ROOT)
        self.assertNotIn('class="identity"', text)
        self.assertNotIn("<b>0.3</b>", text)

    def test_a_score_without_a_ceiling_still_renders_the_raw_value(self):
        item = sample_item(identity_score=0.205)
        text = listening_page.build_html([item], title="T", base_dir=ROOT)
        self.assertIn("0.205", text)
        self.assertNotIn("of ceiling", text)

    def test_summary_is_collapsible_sorted_and_escapes_speakers_and_models(self):
        summary = {'spy <img src=x>': 'model "abc" & <script>bad</script>',
                   'medic': 'model 4c447d - pretrained 40ep'}
        text = listening_page.build_html([sample_item()], title="T", base_dir=ROOT,
                                        summary=summary)
        self.assertIn('<details class="model-summary">', text)
        self.assertNotIn('<details class="model-summary" open', text)
        self.assertIn('<summary>Speaker models</summary>', text)
        self.assertIn('<dt>spy &lt;img src=x&gt;</dt>', text)
        self.assertIn('<dd>model &quot;abc&quot; &amp; &lt;script&gt;bad&lt;/script&gt;</dd>', text)
        self.assertLess(text.index('<dt>medic</dt>'), text.index('<dt>spy '))
        self.assertLess(text.index('<details '), text.index('<div class="toolbar">'))
        self.assertNotIn('<img src=x>', text)
        self.assertNotIn('<script>bad</script>', text)

    def test_no_metadata_keeps_repeatable_output_without_summary_markup(self):
        items = [sample_item()]
        first = listening_page.build_html(items, title="T", base_dir=ROOT)
        second = listening_page.build_html(items, title="T", base_dir=ROOT)
        self.assertEqual(first, second)
        self.assertEqual(first, listening_page.build_html(
            items, title="T", base_dir=ROOT, summary=None))
        self.assertEqual(first, listening_page.build_html(
            items, title="T", base_dir=ROOT, summary={}))
        self.assertNotIn('model-summary', first)
        self.assertNotIn('<summary>', first)
        self.assertNotIn('item-notes', first)

    def test_write_page_includes_optional_summary_and_item_notes(self):
        with self.temp_dir() as directory:
            output = Path(directory) / "listen.html"
            target = listening_page.write_page(
                [sample_item(notes="take model 4c447d")], output, title="T",
                summary={"unit": "pretrained 40ep"})
            self.assertEqual(target, output)
            text = output.read_text(encoding="utf-8")
            self.assertIn('<dt>unit</dt><dd>pretrained 40ep</dd>', text)
            self.assertIn('<small>take model 4c447d</small>', text)

    def test_rejects_empty_manifest_and_missing_fields(self):
        with self.assertRaisesRegex(ValueError, "at least one item"):
            listening_page.build_html([], title="T", base_dir=ROOT)
        with self.assertRaisesRegex(ValueError, "required fields"):
            listening_page.build_html([{"id": "L1"}], title="T", base_dir=ROOT)

    def test_rejects_duplicate_ids_instead_of_sharing_saved_verdicts(self):
        with self.assertRaisesRegex(ValueError, "duplicate.*id|unique.*id"):
            listening_page.build_html([sample_item(), sample_item()], title="T", base_dir=ROOT)

    def test_rejects_empty_nontext_or_tsv_breaking_ids(self):
        for invalid in ("", "   ", None, 42, "L1\nL2", "L1\tL2", "L1\rL2"):
            with self.subTest(id=invalid), self.assertRaisesRegex(ValueError, "id|ID"):
                listening_page.build_html([sample_item(id=invalid)], title="T", base_dir=ROOT)

    def test_saved_verdict_namespace_changes_with_audio_not_page_location(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            original = root / "english.wav"
            candidate = root / "hungarian.wav"
            original.write_bytes(b"original English")
            candidate.write_bytes(b"first Hungarian take")
            item = sample_item(english_audio=str(original), hungarian_audio=str(candidate))

            def namespace(base):
                page = listening_page.build_html([item], title="T", base_dir=base)
                return re.search(r'const KEY = "([^"]+)";', page).group(1)

            first = namespace(root)
            self.assertEqual(first, namespace(root / "moved-page"))
            candidate.write_bytes(b"replacement Hungarian take")
            second = namespace(root)
            self.assertNotEqual(first, second)
            original.write_bytes(b"replacement English")
            self.assertNotEqual(second, namespace(root))

    def test_feedback_namespace_is_bound_to_card_text_and_clip_order(self):
        first = sample_item()
        second = sample_item(hungarian_text="Megváltozott szöveg")

        def key(items):
            page = listening_page.build_html(items, title="T", base_dir=ROOT)
            return re.search(r'const KEY = "([^"]+)";', page).group(1)

        self.assertNotEqual(key([first]), key([second]))
        comparison = {"id": "C1", "clips": [{"audio": "one.wav"}, {"audio": "two.wav"}]}
        reverse = {**comparison, "clips": list(reversed(comparison["clips"]))}
        self.assertNotEqual(key([comparison]), key([reverse]))

    def test_audio_far_from_the_page_gets_a_climbing_relative_path(self):
        with self.temp_dir() as directory:
            text = listening_page.build_html([sample_item()], title="T",
                                             base_dir=directory)
        self.assertIn('src="../../../input/sound/vo/announcer_alert.mp3"', text)

    def test_cli_writes_the_page_and_checks_files(self):
        with self.temp_dir() as directory:
            root = Path(directory)
            wav = root / "hu.wav"
            wav.write_bytes(b"RIFF")
            manifest = root / "items.json"
            manifest.write_text(json.dumps([sample_item(hungarian_audio=str(wav))]))
            output = root / "page.html"
            self.assertEqual(listening_page.main(["--items", str(manifest),
                                                  "--output", str(output),
                                                  "--title", "T", "--check-files"]), 0)
            self.assertTrue(output.is_file())
            self.assertIn("Riadó!", output.read_text(encoding="utf-8"))

    def test_cli_fails_when_a_checked_file_is_missing(self):
        with self.temp_dir() as directory:
            root = Path(directory)
            manifest = root / "items.json"
            manifest.write_text(json.dumps([sample_item(hungarian_audio=str(root / "gone.wav"))]))
            self.assertEqual(listening_page.main(["--items", str(manifest),
                                                  "--output", str(root / "page.html"),
                                                  "--check-files"]), 1)

    def test_comparison_renders_one_player_per_clip_with_order_labels(self):
        item = {"id": "C1", "speaker": "unit", "kind": "comparison",
                "clips": [{"label": "base", "audio": "base.wav"},
                          {"label": "candidate", "audio": "candidate.wav"},
                          {"label": "third", "audio": "third.wav"}],
                "text": "Magyar szöveg", "reference_text": "English text"}
        text = listening_page.build_html([item], title="T", base_dir=ROOT)
        self.assertEqual(text.count("<audio "), 3)
        self.assertIn("<label>A</label>", text)
        self.assertIn("<label>B</label>", text)
        self.assertIn("<label>C</label>", text)
        self.assertLess(text.index("base.wav"), text.index("candidate.wav"))
        self.assertIn("Magyar szöveg", text)
        self.assertIn("English text", text)

    def test_blind_comparison_order_is_stable_and_hides_manifest_labels(self):
        item = {"id": "C2", "kind": "comparison", "blind": True, "seed": 19,
                "clips": [{"label": "private-arm-amber", "audio": "one.wav"},
                          {"label": "private-arm-violet", "audio": "two.wav"},
                          {"label": "private-arm-cyan", "audio": "three.wav"}]}
        first = listening_page.build_html([item], title="T", base_dir=ROOT)
        second = listening_page.build_html([item], title="T", base_dir=ROOT)
        self.assertEqual(first, second)
        for label in (clip["label"] for clip in item["clips"]):
            self.assertNotIn(label, first)
        order = [first.index(f"{name}.wav") for name in ("one", "two", "three")]
        self.assertNotEqual(order, sorted(order))

    def test_non_blind_comparison_keeps_manifest_order(self):
        item = {"id": "C3", "kind": "comparison", "blind": False,
                "clips": [{"label": "x", "audio": "first.wav"},
                          {"label": "y", "audio": "second.wav"}]}
        text = listening_page.build_html([item], title="T", base_dir=ROOT)
        self.assertLess(text.index("first.wav"), text.index("second.wav"))

    def test_preference_controls_and_export_column_are_present(self):
        item = {"id": "C4", "kind": "comparison",
                "clips": [{"label": "x", "audio": "a.wav"},
                          {"label": "y", "audio": "b.wav"}]}
        text = listening_page.build_html([item], title="T", base_dir=ROOT)
        for choice in ("A", "B", "tie", "neither"):
            self.assertIn(f'data-preference="{choice}"', text)
        self.assertIn("entry.preference =", text)
        self.assertIn('"id\\tspeaker\\tkind\\tverdict\\tpreference\\tnote"', text)

    def test_rejects_ambiguous_or_missing_audio_shapes(self):
        comparison = {"id": "C5", "kind": "comparison",
                      "clips": [{"label": "x", "audio": "a.wav"}]}
        with self.assertRaisesRegex(ValueError, "ambiguous manifest"):
            listening_page.build_html([sample_item(**comparison)], title="T", base_dir=ROOT)
        with self.assertRaisesRegex(ValueError, "either comparison clips or english_audio/hungarian_audio"):
            listening_page.build_html([{"id": "C6"}], title="T", base_dir=ROOT)


if __name__ == "__main__":
    unittest.main()
