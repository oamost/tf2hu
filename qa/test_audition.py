"""Tests for the owner-facing identity audition renderer."""
import contextlib
import csv
import io
import json
import hashlib
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

from qa.listening_page import write_page
from qa.test_generate_dub import _SyntheticRuntimeTests
from run.audition import (DEFAULT_ROOT, ROOT, _forced_accept, _gate_notes,
                          _identity_summary, _load_identity, _speaker_summary,
                          _take_path, main)


def plan_for(lines, *, model_hash="0" * 64):
    return {"blocked_reason": None, "rvc_model_hash": model_hash,
            "pending_lines": lines}


def fixture_line_hash(line_id):
    return hashlib.sha256(("line:" + line_id).encode("utf-8")).hexdigest()


def fixture_recipe_hash(line_id):
    return hashlib.sha256(("recipe:" + line_id).encode("utf-8")).hexdigest()


def line(line_id, rel_path="compmode/example_01.mp3", seconds=2.0,
         hungarian="Szia barátom", english="Hi friend", voice_speaker=None):
    row = {"line_id": line_id, "rel_path": rel_path, "variant": "base",
           "seconds": seconds, "hungarian": hungarian, "english": english,
           "line_hash": fixture_line_hash(line_id),
           "recipe_hash": fixture_recipe_hash(line_id)}
    if voice_speaker:
        row["voice_speaker"] = voice_speaker
    return row


def write_take_ledger(directory, speaker, line_id, take, model_hash, *,
                      line_hash=None, recipe_hash=None, audition_only=True,
                      preview=True):
    entry = {"rvc_model_hash": model_hash,
             "output_sha256": hashlib.sha256(take.read_bytes()).hexdigest(),
             "line_hash": fixture_line_hash(line_id) if line_hash is None else line_hash,
             "recipe_hash": (fixture_recipe_hash(line_id)
                             if recipe_hash is None else recipe_hash)}
    if audition_only:
        entry["audition_only"] = True
    if preview:
        entry["preview"] = True
    (Path(directory) / "ledger.json").write_text(json.dumps({speaker: {line_id: entry}}))


class ForcedAcceptTests(unittest.TestCase):
    def test_measurement_is_kept_while_the_line_is_still_written(self):
        gate = mock.Mock(return_value={"reports": [{"passed": False, "similarity": 0.21}]})
        wrapped = _forced_accept(gate)
        result = wrapped([{"id": "L1"}], language="hu")
        report = result["reports"][0]
        self.assertTrue(report["passed"])
        self.assertFalse(report["audition_passed"])
        self.assertEqual(report["similarity"], 0.21)
        gate.assert_called_once_with([{"id": "L1"}], language="hu")

    def test_a_gate_that_returns_no_reports_is_passed_through_unchanged(self):
        wrapped = _forced_accept(lambda items, **kwargs: None)
        self.assertIsNone(wrapped([]))

    def test_every_report_is_forced_and_not_only_the_first(self):
        wrapped = _forced_accept(lambda items, **kwargs: {
            "reports": [{"passed": False}, {"passed": True}]})
        reports = wrapped([])["reports"]
        self.assertEqual([report["passed"] for report in reports], [True, True])
        self.assertEqual([report["audition_passed"] for report in reports],
                         [False, True])


class TakePathTests(unittest.TestCase):
    def test_take_lands_under_sound_vo_mirroring_the_game_path(self):
        path = _take_path(Path("/stage/output"), "compmode/a_01.mp3")
        self.assertEqual(path, Path("/stage/output/sound/vo/compmode/a_01.mp3"))

    def test_default_root_is_inside_staging_not_output(self):
        self.assertEqual(DEFAULT_ROOT, ROOT / "bin/staging/audition")
        self.assertNotEqual(DEFAULT_ROOT, ROOT / "output")


class MainTests(_SyntheticRuntimeTests):
    def test_resume_checks_the_audition_output_with_the_real_planner(self):
        from run.generate_dub import plan_speaker
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            model = root / "models/unit"
            model.mkdir(parents=True)
            (model / "model.pth").write_bytes(b"weights")
            digest = hashlib.sha256(b"weights").hexdigest()
            (model / "provenance.txt").write_text(json.dumps({
                "model_hash": digest, "validation": {"passed": True, "model_hash": digest,
                "gate": {"status": "PASS", "criteria_version": "textless-v2"}}}))
            row = {**line("L1"), "line_hash": "line", "voice_speaker": "unit"}
            take = _take_path(root / "output", row["rel_path"])
            take.parent.mkdir(parents=True)
            take.write_bytes(b"completed audition")
            with mock.patch("run.generate_dub.load_speaker_lines", return_value=[row]), \
                    mock.patch("mapping.reference_set.references_for", return_value=()), \
                    mock.patch("run.generate_dub.run_dub",
                               side_effect=AssertionError("take requires a fresh render")) as render:
                planned = plan_speaker("unit", require_rvc=True, model_store=root / "models",
                                       output_root=root / "output", seed=73)["pending_lines"][0]
                (root / "ledger.json").write_text(json.dumps({"unit": {"L1": {
                    "line_hash": "line", "refs_hash": planned["refs_hash"],
                    "recipe_hash": planned["recipe_hash"], "audition_only": True,
                    "rvc_model_hash": digest,
                    "output_sha256": hashlib.sha256(b"completed audition").hexdigest()}}}))
                self.assertEqual(main(["--speakers", "unit", "--count", "1", "--root",
                                        directory, "--seed", "73", "--model-store", str(root / "models")]), 0)
                render.assert_not_called()
                self.assertEqual(take.read_bytes(), b"completed audition")
                # A reused planning snapshot must never cache delivered bytes.
                # Same-size tampering is pending again, without rewriting the
                # prior ledger or silently approving the changed preview.
                before = (root / "ledger.json").read_bytes()
                take.write_bytes(b"corrupted audition")
                with self.assertRaisesRegex(AssertionError, "fresh render"):
                    main(["--speakers", "unit", "--count", "1", "--root", directory,
                          "--seed", "73", "--model-store", str(root / "models")])
                self.assertEqual(render.call_args.kwargs["line_ids"], {"unit": ["L1"]})
                self.assertEqual((root / "ledger.json").read_bytes(), before)
            self.assertEqual(take.read_bytes(), b"corrupted audition")
            self.assertTrue((root / "listen.html").is_file())

    def test_a_second_render_only_fills_in_the_missing_takes(self):
        """An interrupted audition must resume instead of refusing its own work.

        The selection is fixed by (speaker, seed), while ``run_dub`` refuses a
        requested line that the ledger already proves complete, so a plain rerun
        raised "requested lines are not pending" instead of rendering the few
        takes that failed.
        """
        model_hash = "a" * 64
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            first = line("L1")
            second = line("L2", rel_path="compmode/example_02.mp3")
            take_one = _take_path(root / "output", first["rel_path"])
            take_one.parent.mkdir(parents=True)
            take_one.write_bytes(b"take-one")
            write_take_ledger(directory, "unit", "L1", take_one, model_hash)
            selection_plan = plan_for([first, second], model_hash=model_hash)
            resume_plan = plan_for([second], model_hash=model_hash)

            def fake_run(**kwargs):
                self.assertEqual(kwargs["line_ids"], {"unit": ["L2"]})
                take = _take_path(root / "output", second["rel_path"])
                take.parent.mkdir(parents=True, exist_ok=True)
                take.write_bytes(b"take-two")
                ledger = json.loads((root / "ledger.json").read_text())
                ledger.setdefault("unit", {})["L2"] = {
                    "rvc_model_hash": model_hash,
                    "line_hash": second["line_hash"],
                    "recipe_hash": second["recipe_hash"],
                    "audition_only": True, "preview": True,
                    "output_sha256": hashlib.sha256(b"take-two").hexdigest()}
                (root / "ledger.json").write_text(json.dumps(ledger))
                return {"gate": {}}

            with mock.patch("run.generate_dub.plan_speaker",
                            side_effect=[selection_plan, resume_plan]), \
                    mock.patch("run.generate_dub.run_dub", side_effect=fake_run) as run, \
                    mock.patch("qa.listening_page.write_page", wraps=write_page):
                main(["--speakers", "unit", "--count", "2", "--root", directory])
            self.assertEqual(run.call_count, 1)
            rows = (root / "audition.tsv").read_text().splitlines()
            self.assertEqual(len(rows) - 1, 2)

    def test_a_complete_audition_does_not_render_or_refuse(self):
        model_hash = "a" * 64
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            root = Path(directory)
            only = line("L1")
            take = _take_path(root / "output", only["rel_path"])
            take.parent.mkdir(parents=True)
            take.write_bytes(b"take-one")
            write_take_ledger(directory, "unit", "L1", take, model_hash)
            with mock.patch("run.generate_dub.plan_speaker",
                            side_effect=[plan_for([only], model_hash=model_hash),
                                         plan_for([])]), \
                    mock.patch("run.generate_dub.run_dub") as run, \
                    mock.patch("qa.listening_page.write_page", wraps=write_page):
                main(["--speakers", "unit", "--count", "1", "--root", directory])
            run.assert_not_called()

    def test_missing_take_fails_closed_and_names_the_line(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            with mock.patch("run.generate_dub.plan_speaker",
                            return_value=plan_for([line("L1")])):
                with self.assertRaises(RuntimeError) as raised:
                    main(["--speakers", "unit", "--count", "1", "--skip-render",
                          "--root", directory])
        self.assertIn("unit:L1", str(raised.exception))

    def test_blocked_speaker_stops_before_any_render(self):
        blocked = {"blocked_reason": "rvc model missing", "rvc_model_hash": None,
                   "pending_lines": []}
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            with mock.patch("run.generate_dub.plan_speaker", return_value=blocked), \
                    mock.patch("run.generate_dub.run_dub") as run:
                with self.assertRaises(RuntimeError) as raised:
                    main(["--speakers", "unit", "--root", directory])
        self.assertIn("rvc model missing", str(raised.exception))
        run.assert_not_called()

    def test_page_and_sidecar_record_the_model_that_produced_each_take(self):
        model_hash = "a" * 64
        plan = plan_for([line("L1")], model_hash=model_hash)
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "L1", take, model_hash)
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("qa.listening_page.write_page", wraps=write_page) as page:
                main(["--speakers", "unit", "--count", "1", "--skip-render",
                      "--root", directory])
            items = page.call_args.args[0]
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["id"], "unit:L1")
            self.assertTrue(items[0]["english_audio"].endswith("sound/vo/compmode/example_01.mp3"))
            self.assertTrue(items[0]["hungarian_audio"].endswith("example_01.mp3"))
            rows = (Path(directory) / "audition.tsv").read_text().splitlines()
            header = rows[0].split("\t")
            record = dict(zip(header, rows[1].split("\t")))
            self.assertEqual(record["speaker"], "unit")
            self.assertEqual(record["model_sha256"], model_hash)
            # The audition force-accepts, so the real verdict must survive here.
            for column in ("gate_similarity", "gate_passed_in_production", "short_line"):
                self.assertIn(column, header)
            selection = json.loads((Path(directory) / "selection.json").read_text())
            self.assertEqual(selection["speakers"]["unit"][0]["line_id"], "L1")

    def test_real_page_and_sidecar_bind_ledger_model_not_planned_model(self):
        from qa.signoff import SignoffStore
        planned = "a" * 64
        rendered = "f" * 64
        plan = plan_for([line("L1")], model_hash=planned)
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            take = root / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "L1", take, rendered)
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan):
                self.assertEqual(main(["--speakers", "unit", "--count", "1", "--root",
                                       directory, "--skip-render"]), 0)
            with (root / "audition.tsv").open(newline="") as handle:
                row = next(csv.DictReader(handle, delimiter="\t"))
            self.assertEqual(row["model_sha256"], rendered)
            self.assertEqual(SignoffStore(root, root / "signoff.tsv").append(
                date="2026-10-27", speaker="unit", verdict="accept", basis="owner-ear",
                seed=42, note="test fixture")["model_sha256"], rendered)
            self.assertIn("model " + rendered[:12], (root / "listen.html").read_text())
            self.assertNotIn("model " + planned[:12], (root / "listen.html").read_text())

    def test_old_ledger_takes_do_not_inherit_new_plan_acceptance(self):
        plan = plan_for([line("L1")], model_hash="a" * 64)
        plan["acceptance_reason"] = "new weights accepted"
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "L1", take, "b" * 64)
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan):
                main(["--speakers", "unit", "--count", "1", "--root", directory,
                      "--skip-render"])
            html = (Path(directory) / "listen.html").read_text()
            self.assertNotIn("new weights accepted", html)
            self.assertIn("different from current plan", html)

    def test_skip_render_refuses_to_relabel_takes_without_ledger_evidence(self):
        plan = plan_for([line("L1")], model_hash="a" * 64)
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan):
                with self.assertRaisesRegex(RuntimeError, "ledger|render again"):
                    main(["--speakers", "unit", "--count", "1", "--root", directory,
                          "--skip-render"])

    def test_skip_render_refuses_replaced_take_with_old_ledger(self):
        plan = plan_for([line("L1")], model_hash="a" * 64)
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"old-take")
            write_take_ledger(directory, "unit", "L1", take, plan["rvc_model_hash"])
            take.write_bytes(b"new-take")
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan):
                with self.assertRaisesRegex(RuntimeError, "ledger/take mismatch"):
                    main(["--speakers", "unit", "--count", "1", "--root", directory,
                          "--skip-render"])
            self.assertFalse((Path(directory) / "listen.html").exists())

    def test_render_refuses_to_publish_when_ledger_cannot_prove_model(self):
        plan = plan_for([line("L1")], model_hash="a" * 64)
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("run.generate_dub.run_dub", return_value={"gate": {}}):
                with self.assertRaisesRegex(RuntimeError, "ledger|render again"):
                    main(["--speakers", "unit", "--count", "1", "--root", directory])
            self.assertFalse((Path(directory) / "listen.html").exists())

    def test_shortfall_is_reported_instead_of_failing_the_page(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "L1", take, "0" * 64)
            with mock.patch("run.generate_dub.plan_speaker",
                            return_value=plan_for([line("L1")])), \
                    mock.patch("qa.listening_page.write_page", wraps=write_page):
                code = main(["--speakers", "unit", "--count", "10", "--skip-render",
                             "--root", directory])
        self.assertEqual(code, 0)


class NoteTests(unittest.TestCase):
    def test_a_rejected_line_is_labelled_as_such_on_the_page(self):
        notes = _gate_notes({"L1": {"similarity": 0.61, "passed": False}})
        self.assertIn("0.61", notes["L1"])
        self.assertIn("below production threshold", notes["L1"])

    def test_an_accepted_line_carries_only_its_score(self):
        notes = _gate_notes({"L1": {"similarity": 0.93, "passed": True}})
        self.assertNotIn("below production threshold", notes["L1"])

    def test_a_verdict_without_a_score_produces_no_note(self):
        self.assertEqual(_gate_notes({"L1": {"similarity": None}}), {})

    def test_summary_reports_shortfall_rejections_and_the_model(self):
        plan = {"rvc_model_hash": "a" * 64}
        verdicts = [{"passed": False, "similarity": 0.44},
                    {"passed": True, "similarity": 0.71}]
        summary = _speaker_summary("unit", plan, Path("/nonexistent-models"), 8, 10,
                                   verdicts)
        self.assertIn("8 of 10 lines (only 8 pending for this speaker)", summary)
        self.assertIn("aaaaaaaaaaaa", summary)
        self.assertIn("1 line(s) production would reject", summary)
        self.assertIn("gate mean 0.57", summary)
        self.assertIn("min 0.44 over 2 line(s)", summary)

    def test_summary_gate_figures_belong_to_that_speaker_only(self):
        plan = {"rvc_model_hash": "a" * 64}
        model_store = Path("/nonexistent-models")
        first = _speaker_summary("unit", plan, model_store, 2, 2,
                                 [{"similarity": 0.90}, {"similarity": 0.92}])
        second = _speaker_summary("unit", plan, model_store, 2, 2,
                                  [{"similarity": 0.40}, {"similarity": 0.50}])
        self.assertIn("gate mean 0.91", first)
        self.assertIn("gate mean 0.45", second)
        self.assertNotIn("0.91", second)

    def test_summary_does_not_invent_a_gate_when_nothing_was_scored(self):
        summary = _speaker_summary("unit", {"rvc_model_hash": None},
                                   Path("/nonexistent-models"), 2, 2,
                                   [{"similarity": None}])
        self.assertNotIn("gate mean", summary)

    def test_summary_says_so_when_provenance_cannot_be_read(self):
        summary = _speaker_summary("unit", {"rvc_model_hash": None},
                                    Path("/nonexistent-models"), 10, 10, [])
        self.assertIn("provenance unreadable", summary)
        self.assertIn("10 lines", summary)

    def test_accepted_own_model_shows_its_real_acceptance_basis_not_preview(self):
        plan = {"rvc_model_hash": "c" * 64, "preview_only": False,
                "acceptance_reason": "owner-ear acceptance signed 2026-10-27"}
        summary = _speaker_summary("unit", plan, Path("/nonexistent-models"), 1, 1, [])
        self.assertIn("owner-ear acceptance signed 2026-10-27", summary)
        self.assertNotIn("PREVIEW ONLY", summary)


class ForcedAcceptVisibilityTests(unittest.TestCase):
    def test_saved_diagnostic_for_other_take_bytes_is_refused(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            take = _take_path(root / "output", "compmode/example_01.mp3")
            take.parent.mkdir(parents=True)
            take.write_bytes(b"new take")
            write_take_ledger(root, "unit", "L1", take, "a" * 64)
            (root / "gate-verdicts.json").write_text(json.dumps({"schema": 2,
                "model_sha256": {"unit": "a" * 64}, "verdicts": [{"line_id": "L1",
                "passed": True, "similarity": 0.99,
                "audio_sha256": hashlib.sha256(b"old take").hexdigest()}]}))
            with mock.patch("run.generate_dub.plan_speaker",
                            return_value=plan_for([line("L1")], model_hash="a" * 64)):
                with self.assertRaisesRegex(RuntimeError, "different take|measure-takes"):
                    main(["--speakers", "unit", "--count", "1", "--root", directory,
                          "--skip-render"])

    def test_identity_report_for_other_take_or_model_is_suppressed(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            path = Path(directory) / "identity.json"
            path.write_text(json.dumps({"takes": [{"line_id": "L1", "speaker": "unit",
                "score": 0.99, "ceiling": 0.9, "ratio_to_ceiling": 1.1,
                "model_sha256": "a" * 64, "audio_sha256": "b" * 64}],
                "speakers": {"unit": {"median": 0.99, "n": 1}}}))
            for audio_hash, model_hash in (("c" * 64, "a" * 64), ("b" * 64, "d" * 64)):
                with self.subTest(audio=audio_hash, model=model_hash):
                    try:
                        scores, speakers = _load_identity(path, take_hashes={"L1": audio_hash},
                                                         model_hashes={"L1": model_hash})
                    except TypeError as exc:
                        self.fail(f"identity binding missing: {exc}")
                    self.assertIsNone(scores["L1"]["score"])
                    self.assertEqual(_identity_summary(speakers.get("unit")), "")

    def test_a_forced_line_shows_its_real_verdict_in_the_sidecar(self):
        plan = plan_for([line("L1")])
        gate = {"verdicts": [{"line_id": "L1", "similarity": 0.61, "passed": True,
                              "audition_passed": False,
                              "short_line": False}],
                "mean_similarity": 0.61, "min_similarity": 0.61}
        report = {"failed_lines": 0, "failed_batches": [], "gate": gate}
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "L1", take, plan["rvc_model_hash"])
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("run.generate_dub.run_dub", return_value=report), \
                    mock.patch("qa.listening_page.write_page", wraps=write_page) as page:
                main(["--speakers", "unit", "--count", "1", "--root", directory])
            rows = (Path(directory) / "audition.tsv").read_text().splitlines()
            self.assertEqual(len(rows[0].split("\t")), len(rows[1].split("\t")))
            record = dict(zip(rows[0].split("\t"), rows[1].split("\t")))
            self.assertEqual(record["gate_similarity"], "0.61")
            self.assertEqual(record["gate_passed_in_production"], "False")
            self.assertEqual(record["voice_donor"], "")
            item = page.call_args.args[0][0]
            self.assertIn("below production threshold", item["notes"])
            self.assertIn("audition-forced", item["notes"])

    def test_reused_take_without_measurements_is_explicitly_unmeasured(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            take = _take_path(root / "output", "compmode/example_01.mp3")
            take.parent.mkdir(parents=True)
            take.write_bytes(b"take")
            write_take_ledger(root, "unit", "L1", take, "a" * 64)
            with mock.patch("run.generate_dub.plan_speaker",
                            return_value=plan_for([line("L1")], model_hash="a" * 64)):
                main(["--speakers", "unit", "--count", "1", "--root", directory,
                      "--skip-render"])
            self.assertIn("gate not measured", (root / "listen.html").read_text())
            with (root / "audition.tsv").open(newline="") as stream:
                row = next(csv.DictReader(stream, delimiter="\t"))
            self.assertEqual(row["measurement_status"], "unavailable")
            self.assertEqual(row["gate_passed_in_production"], "")

    def test_finished_take_measurements_cover_every_card_without_changing_audio(self):
        import run.audition as audition
        self.assertTrue(hasattr(audition, "_measure_takes"), "finished-take measurement missing")
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            rendered = {}
            rows = [line("L1", seconds=1.0, hungarian="Ez itt rendben van"),
                    line("L2", seconds=1.0, hungarian="Ez itt másik mondat")]
            for row in rows:
                take = root / (row["line_id"] + ".wav")
                with wave.open(str(take), "wb") as stream:
                    stream.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
                    stream.writeframes(b"\x88\x13\x78\xec" * 22050)
                rendered[row["line_id"]] = take
            before = {key: path.read_bytes() for key, path in rendered.items()}
            gate = audition._measure_takes({"unit": rows}, rendered,
                transcriber=lambda path: "Ez itt rendben van" if path.stem == "L1" else "semmi")
            verdicts = {v["line_id"]: v for v in gate["verdicts"]}
            self.assertEqual(set(verdicts), {"L1", "L2"})
            self.assertTrue(verdicts["L1"]["passed"])
            self.assertFalse(verdicts["L2"]["passed"])
            for key, verdict in verdicts.items():
                self.assertEqual(verdict["measurement_status"], "measured")
                self.assertEqual(verdict["measurement_scope"], "finished-audition-audio")
                self.assertEqual(verdict["audio_sha256"], hashlib.sha256(before[key]).hexdigest())
                self.assertEqual(rendered[key].read_bytes(), before[key])
                self.assertAlmostEqual(verdict["duration_ratio"], 1.0)

    def test_measure_takes_cli_rebuilds_diagnostics_without_rendering(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            take = _take_path(root / "output", "compmode/example_01.mp3")
            take.parent.mkdir(parents=True)
            take.write_bytes(b"take")
            write_take_ledger(root, "unit", "L1", take, "a" * 64)
            measured = {"verdicts": [{"line_id": "L1", "similarity": 0.9,
                "passed": True, "short_line": False, "measurement_status": "measured",
                "measurement_scope": "finished-audition-audio", "duration_ratio": 1.1,
                "audio_sha256": hashlib.sha256(b"take").hexdigest()}]}
            with mock.patch("run.generate_dub.plan_speaker",
                            return_value=plan_for([line("L1")], model_hash="a" * 64)), \
                    mock.patch("run.audition._measure_takes", return_value=measured), \
                    mock.patch("run.generate_dub.run_dub", side_effect=AssertionError("rendered")):
                self.assertEqual(main(["--speakers", "unit", "--count", "1", "--root", directory,
                                       "--skip-render", "--measure-takes"]), 0)
            saved = json.loads((root / "gate-verdicts.json").read_text())
            self.assertEqual(saved["verdicts"], measured["verdicts"])
            self.assertIn("not full production QA", (root / "listen.html").read_text())
            self.assertEqual(take.read_bytes(), b"take")

    def test_measurement_failure_on_short_line_does_not_become_a_pass(self):
        from run.audition import _measure_takes
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            take = Path(directory) / "take.wav"
            with wave.open(str(take), "wb") as stream:
                stream.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
                stream.writeframes(b"\x88\x13\x78\xec" * 22050)
            def broken(path):
                raise RuntimeError("offline ASR unavailable")
            verdict = _measure_takes({"unit": [line("L1", seconds=1, hungarian="Szia")]},
                                    {"L1": take}, transcriber=broken)["verdicts"][0]
            self.assertTrue(verdict["short_line"])
            self.assertFalse(verdict["passed"])
            self.assertEqual(verdict["measurement_status"], "unavailable")

    def test_stale_gate_criteria_are_labelled_preview_even_when_planner_says_ready(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            model = Path(directory)
            (model / "model.pth").write_bytes(b"old weights")
            digest = hashlib.sha256(b"old weights").hexdigest()
            (model / "provenance.txt").write_text(json.dumps({"model_hash": digest,
                "validation": {"passed": True, "model_hash": digest,
                               "gate": {"status": "PASS"}}}))
            summary = _speaker_summary("administrator", {"rvc_ready": True,
                "rvc_model_hash": digest, "rvc_model_dir": model}, model.parent, 10, 10, [])
            self.assertIn("PREVIEW ONLY", summary)
            self.assertIn("not current", summary)

    def test_unusable_scores_are_named_instead_of_averaged_into_the_gate(self):
        plan = {"rvc_model_hash": "a" * 64}
        summary = _speaker_summary("unit", plan, Path("/nonexistent-models"), 2, 2,
                                   [{"similarity": float("nan")},
                                    {"similarity": 0.644}])
        self.assertIn("gate mean 0.64", summary)
        self.assertIn("1 line(s) with unusable scores", summary)

    def test_skip_render_refuses_verdicts_from_a_different_model(self):
        plan = plan_for([line("L1")])
        report = {"failed_lines": 0, "failed_batches": [],
                  "gate": {"verdicts": [{"line_id": "L1", "similarity": 0.9,
                                         "passed": True, "short_line": False}]}}
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "L1", take, plan["rvc_model_hash"])
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("run.generate_dub.run_dub", return_value=report), \
                    mock.patch("qa.listening_page.write_page", wraps=write_page):
                main(["--speakers", "unit", "--count", "1", "--root", directory])
            newer = dict(plan, rvc_model_hash="e" * 64)
            write_take_ledger(directory, "unit", "L1", take, "e" * 64)
            with mock.patch("run.generate_dub.plan_speaker", return_value=newer):
                with self.assertRaisesRegex(RuntimeError, "different model"):
                    main(["--speakers", "unit", "--count", "1", "--root", directory,
                          "--skip-render"])
            write_take_ledger(directory, "unit", "L1", take, plan["rvc_model_hash"])
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("qa.listening_page.write_page", wraps=write_page):
                self.assertEqual(main(["--speakers", "unit", "--count", "1",
                                       "--root", directory, "--skip-render"]), 0)

    def test_saved_verdicts_are_bound_to_the_model_the_ledger_records(self):
        only = line("L1")
        plan = plan_for([only])
        plan["rvc_model_hash"] = "a" * 64
        ledger = {"unit": {"L1": {"rvc_model_hash": "f" * 64,
                                  "line_hash": only["line_hash"],
                                  "recipe_hash": only["recipe_hash"],
                                  "audition_only": True, "preview": True,
                                  "output_sha256": hashlib.sha256(b"fake-take").hexdigest()}}}

        def fake_render(**kwargs):
            Path(kwargs["ledger_path"]).write_text(json.dumps(ledger))
            return {"failed_lines": 0, "failed_batches": [],
                    "gate": {"verdicts": [{"line_id": "L1", "similarity": 0.9,
                                           "passed": True, "short_line": False}]}}

        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("run.generate_dub.run_dub", side_effect=fake_render), \
                    mock.patch("qa.listening_page.write_page", wraps=write_page):
                main(["--speakers", "unit", "--count", "1", "--root", directory])
            saved = json.loads((Path(directory) / "gate-verdicts.json").read_text())
            self.assertEqual(saved["model_sha256"]["unit"], "f" * 64)
            with (Path(directory) / "audition.tsv").open(newline="") as handle:
                self.assertEqual(next(csv.DictReader(handle, delimiter="\t"))["model_sha256"],
                                 "f" * 64)
            self.assertIn("model " + "f" * 12,
                          (Path(directory) / "listen.html").read_text())

    def test_render_converts_with_the_store_it_planned_against(self):
        plan = plan_for([line("L1")])
        report = {"failed_lines": 0, "failed_batches": [], "gate": {}}
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "L1", take, plan["rvc_model_hash"])
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("run.generate_dub.run_dub", return_value=report) as render, \
                    mock.patch("qa.listening_page.write_page", wraps=write_page):
                main(["--speakers", "unit", "--count", "1", "--root", directory,
                      "--model-store", "/somewhere/else"])
            self.assertEqual(str(render.call_args.kwargs["model_store"]), "/somewhere/else")

    def test_a_donor_mapped_speaker_says_whose_model_it_borrowed(self):
        plan = plan_for([line("L1")])
        plan["voice_donor"] = "scout"
        plan["rvc_model_hash"] = "d" * 64
        report = {"failed_lines": 0, "failed_batches": [], "gate": {}}
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            store = Path(directory) / "store"
            (store / "scout").mkdir(parents=True)
            (store / "scout" / "provenance.txt").write_text(
                '{"command": ["train", "--pretrain-g", "x"]}')
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "L1", take, plan["rvc_model_hash"])
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("run.generate_dub.run_dub", return_value=report), \
                    mock.patch("qa.listening_page.write_page", wraps=write_page) as page:
                main(["--speakers", "unit", "--count", "1", "--root", directory,
                      "--model-store", str(store)])
            summary = page.call_args.kwargs["summary"]["unit"]
            self.assertIn("identity model borrowed from scout", summary)
            self.assertIn("pretrained base fine-tune", summary)
            rows = (Path(directory) / "audition.tsv").read_text().splitlines()
            record = dict(zip(rows[0].split("\t"), rows[1].split("\t")))
            self.assertEqual(record["voice_donor"], "scout")
            self.assertEqual(record["model_sha256"], "d" * 64)


class CandidateAuditionTests(unittest.TestCase):
    """The owner may audition one checked candidate without promoting it."""

    CANDIDATE = "/store/_candidates/unit/" + "a" * 64

    def test_candidate_override_reaches_both_planning_and_rendering(self):
        plan = plan_for([line("L1")])
        report = {"failed_lines": 0, "failed_batches": [], "gate": {}}
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "L1", take, plan["rvc_model_hash"])
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan) as planned, \
                    mock.patch("run.generate_dub.run_dub", return_value=report) as render, \
                    mock.patch("qa.listening_page.write_page", wraps=write_page):
                self.assertEqual(main(["--speakers", "unit", "--count", "1", "--root",
                                       directory, "--candidate-model",
                                       "unit=" + self.CANDIDATE]), 0)
            expected = {"unit": self.CANDIDATE}
            self.assertEqual(planned.call_args.kwargs["candidate_models"], expected)
            self.assertEqual(render.call_args.kwargs["candidate_models"], expected)

    def test_skip_render_refuses_when_takes_came_from_a_different_model(self):
        plan = plan_for([line("L1")], model_hash="a" * 64)
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"old-take")
            write_take_ledger(directory, "unit", "L1", take, "b" * 64)
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan):
                with self.assertRaisesRegex(RuntimeError, "requested candidate"):
                    main(["--speakers", "unit", "--count", "1", "--root", directory,
                          "--skip-render", "--candidate-model", "unit=" + self.CANDIDATE])
            self.assertFalse((Path(directory) / "listen.html").exists())

    def test_candidate_for_a_speaker_not_auditioned_is_refused(self):
        with self.assertRaises(SystemExit):
            main(["--speakers", "unit", "--candidate-model", "other=" + self.CANDIDATE])

    def test_summary_reads_lineage_from_the_selected_model_directory(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            candidate = Path(directory) / "candidate"
            candidate.mkdir()
            (candidate / "provenance.txt").write_text(
                json.dumps({"command": ["train", "--pretrain-g", "x"]}), encoding="utf-8")
            summary = _speaker_summary("unit", {"rvc_model_hash": "c" * 64,
                                                "rvc_model_dir": str(candidate)},
                                       Path("/nonexistent-models"), 1, 1, [])
        self.assertIn("pretrained base fine-tune", summary)
        self.assertNotIn("provenance unreadable", summary)

    def test_foreign_owned_lines_are_not_auditioned_under_the_wrong_speaker(self):
        plan = plan_for([line("OWN1"),
                         line("FRGN1", voice_speaker="bombinomicon")])
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "OWN1", take, plan["rvc_model_hash"])
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("qa.listening_page.write_page", wraps=write_page) as page:
                self.assertEqual(main(["--speakers", "unit", "--count", "2", "--root",
                                       directory, "--skip-render"]), 0)
            selection = json.loads((Path(directory) / "selection.json").read_text())
            self.assertEqual([row["line_id"] for row in selection["speakers"]["unit"]],
                             ["OWN1"])
            self.assertEqual([item["id"] for item in page.call_args.args[0]], ["unit:OWN1"])


class ForeignOwnerAuditionTests(unittest.TestCase):
    def test_a_ready_speaker_is_not_labelled_preview_for_another_owners_block(self):
        plan = plan_for([line("OWN1")])
        plan["rvc_ready"] = True
        plan["blocked_reason"] = ("bombinomicon: missing validation verdict "
                                  "(hash-bound PASS or owner-ear acceptance for current model bytes)")
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            take = Path(directory) / "output/sound/vo/compmode/example_01.mp3"
            take.parent.mkdir(parents=True)
            take.write_bytes(b"fake-take")
            write_take_ledger(directory, "unit", "OWN1", take, plan["rvc_model_hash"])
            with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                    mock.patch("qa.listening_page.write_page", wraps=write_page) as page:
                self.assertEqual(main(["--speakers", "unit", "--count", "1", "--root",
                                       directory, "--skip-render"]), 0)
            summary = page.call_args.kwargs["summary"]["unit"]
        self.assertNotIn("PREVIEW ONLY", summary)
        self.assertNotIn("bombinomicon", summary)


class UnvalidatedModelAuditionTests(_SyntheticRuntimeTests):
    """Exercise the real planner/page; only the GPU-bound renderer is replaced."""

    def test_preview_page_names_the_unvalidated_model_without_a_fabricated_pass(self):
        from mapping.sample_selection import select_samples
        from run.generate_dub import plan_speaker, run_dub

        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            store = root / "store"
            (store / "scout").mkdir(parents=True)
            model = b"unvalidated audition model fixture"
            digest = hashlib.sha256(model).hexdigest()
            (store / "scout/model.pth").write_bytes(model)
            (store / "scout/provenance.txt").write_text(
                json.dumps({"model_hash": digest}), encoding="utf-8")

            strict = plan_speaker("scout", require_rvc=True, model_store=store,
                                  output_root=root / "output", ledger={})
            self.assertFalse(strict["rvc_ready"])
            self.assertIsNotNone(strict["blocked_reason"])
            self.assertFalse(strict.get("preview_only", False))
            production = run_dub(speakers=["scout"], model_store=store,
                                 output_root=root / "output", ledger_path=root / "ledger.json",
                                 use_rvc=True, dry_run=True)
            self.assertEqual(production["blocked_speakers"], ["scout"])

            preview = plan_speaker("scout", require_rvc=True, model_store=store,
                                   output_root=root / "output", ledger={},
                                   allow_unvalidated=True)
            self.assertTrue(preview["preview_only"])
            self.assertFalse(preview["rvc_ready"])
            self.assertIn("missing validation", preview["blocked_reason"])
            selected = select_samples(preview["pending_lines"], count=1, seed=42)[0]
            take = root / "output/sound/vo" / selected["rel_path"]
            take.parent.mkdir(parents=True, exist_ok=True)
            take.write_bytes(b"fixture take")
            write_take_ledger(root, "scout", selected["line_id"], take, digest,
                              line_hash=selected["line_hash"],
                              recipe_hash=selected["recipe_hash"])

            self.assertEqual(main(["--speakers", "scout", "--count", "1",
                                   "--skip-render", "--root", str(root),
                                   "--model-store", str(store)]), 0)
            page = (root / "listen.html").read_text(encoding="utf-8")
            self.assertIn("PREVIEW ONLY", page)
            self.assertIn("not production-ready", page)
            self.assertIn("missing validation", page)
            self.assertNotIn("gate mean", page)
            self.assertNotIn("validation PASS", page)
            sidecar = (root / "audition.tsv").read_text(encoding="utf-8")
            self.assertIn(digest, sidecar)

    def test_render_forwards_preview_permission_to_second_planning(self):
        from mapping.sample_selection import select_samples
        from run.generate_dub import plan_speaker

        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            store = root / "store"
            (store / "scout").mkdir(parents=True)
            model = b"audition conversion fixture"
            (store / "scout/model.pth").write_bytes(model)
            (store / "scout/provenance.txt").write_text(json.dumps({
                "model_hash": hashlib.sha256(model).hexdigest()}), encoding="utf-8")
            preview = plan_speaker("scout", require_rvc=True, model_store=store,
                                   output_root=root / "output", ledger={},
                                   allow_unvalidated=True)
            selected = select_samples(preview["pending_lines"], count=1, seed=42)[0]
            take = root / "output/sound/vo" / selected["rel_path"]
            take.parent.mkdir(parents=True, exist_ok=True)
            take.write_bytes(b"fixture take")
            write_take_ledger(root, "scout", selected["line_id"], take,
                              preview["rvc_model_hash"],
                              line_hash=selected["line_hash"],
                              recipe_hash=selected["recipe_hash"])
            with mock.patch("run.generate_dub.run_dub", return_value={
                    "failed_lines": 0, "failed_batches": [],
                    "gate": {"verdicts": [{"line_id": selected["line_id"],
                                           "similarity": 0.27, "passed": False,
                                           "short_line": False}]}}) as render:
                self.assertEqual(main(["--speakers", "scout", "--count", "1",
                                       "--root", str(root), "--model-store", str(store)]), 0)
            self.assertTrue(render.call_args.kwargs["allow_unvalidated"])
            self.assertTrue(render.call_args.kwargs["use_rvc"])
            self.assertEqual(render.call_args.kwargs["line_ids"],
                             {"scout": [selected["line_id"]]})
            page = (root / "listen.html").read_text(encoding="utf-8")
            self.assertIn("PREVIEW ONLY", page)
            self.assertIn("gate mean 0.27", page)
            self.assertIn("below production threshold", page)
            record = (root / "audition.tsv").read_text(encoding="utf-8").splitlines()
            self.assertEqual(dict(zip(record[0].split("\t"), record[1].split("\t")))[
                "gate_passed_in_production"], "False")

    def test_missing_model_never_reaches_synthesis_even_with_preview_permission(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            with mock.patch("run.generate_dub.run_dub") as render:
                with self.assertRaisesRegex(RuntimeError, "missing trained RVC model"):
                    main(["--speakers", "scout", "--root", str(root),
                          "--model-store", str(root / "missing-store")])
            render.assert_not_called()
            self.assertFalse((root / "selection.json").exists())

    def test_mismatched_model_digest_never_reaches_synthesis(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            store = root / "store/scout"
            store.mkdir(parents=True)
            (store / "model.pth").write_bytes(b"new bytes")
            (store / "provenance.txt").write_text(
                json.dumps({"model_hash": hashlib.sha256(b"old bytes").hexdigest()}),
                encoding="utf-8")
            with mock.patch("run.generate_dub.run_dub") as render:
                with self.assertRaisesRegex(RuntimeError, "model hash differs"):
                    main(["--speakers", "scout", "--root", str(root),
                          "--model-store", str(root / "store")])
            render.assert_not_called()


class IdentityLoadingTests(unittest.TestCase):
    def test_identity_document_is_keyed_by_line_id(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            path = Path(directory) / "identity.json"
            path.write_text(json.dumps({
                "schema_version": 1,
                "speakers": {"unit": {"median": 0.34, "ceiling_leave_one_out": 0.32,
                                      "n": 1}},
                "takes": [{"line_id": "L1", "speaker": "unit", "score": 0.34,
                           "ceiling": 0.32, "ratio_to_ceiling": 1.06},
                          {"line_id": "L2", "speaker": "unit", "score": None,
                           "ceiling": 0.32, "ratio_to_ceiling": None}],
            }), encoding="utf-8")
            scores, speakers = _load_identity(path)
        self.assertEqual(scores["L1"], {"score": 0.34, "ceiling": 0.32,
                                        "ratio_to_ceiling": 1.06})
        self.assertEqual(scores["L2"], {"score": None, "ceiling": 0.32,
                                        "ratio_to_ceiling": None})
        self.assertAlmostEqual(speakers["unit"]["median"], 0.34)

    def test_identity_document_without_a_takes_list_is_rejected(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as directory:
            path = Path(directory) / "identity.json"
            path.write_text(json.dumps({"speakers": {}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                _load_identity(path)

    def test_identity_summary_states_the_bar_it_is_measured_against(self):
        clause = _identity_summary({"median": 0.356, "ceiling_leave_one_out": 0.434,
                                    "n": 10})
        self.assertIn("identity median 0.356", clause)
        self.assertIn("0.434 like-for-like", clause)
        self.assertIn("10 takes", clause)

    def test_identity_summary_is_empty_without_a_measured_median(self):
        self.assertEqual(_identity_summary(None), "")
        self.assertEqual(_identity_summary({"median": None, "n": 0}), "")
        self.assertIn("no usable reference bar",
                      _identity_summary({"median": 0.2, "ceiling_leave_one_out": 0.0,
                                         "n": 3}))


class ProductionReviewProducerTests(unittest.TestCase):
    """Diagnostic output stays unapprovable; a benchmark preview supports a recipe.

    The producer only writes evidence. Every decision below is taken by the real
    ``ProductionDecisionStore`` in a temporary record, never the repository's.
    """

    MODEL = "a" * 64
    TAKE = b"production-review take"

    def measured(self, *, passed=True, **extra):
        verdict = {"line_id": "L1", "similarity": 0.92, "passed": passed,
                   "short_line": False, "measurement_status": "measured",
                   "measurement_scope": "finished-audition-audio",
                   "duration_ratio": 1.0}
        verdict.update(extra)
        return {"verdicts": [verdict]}

    def sidecar(self, root):
        with (root / "audition.tsv").open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            return tuple(reader.fieldnames or ()), next(reader)

    def fixture(self, directory, *, extra=None, omit=()):
        root = Path(directory)
        only = line("L1")
        plan = plan_for([only], model_hash=self.MODEL)
        take = _take_path(root / "output", only["rel_path"])
        take.parent.mkdir(parents=True)

        def fake_run(**kwargs):
            take.write_bytes(self.TAKE)
            entry = {"rvc_model_hash": self.MODEL,
                     "output_sha256": hashlib.sha256(self.TAKE).hexdigest(),
                     "line_hash": only["line_hash"],
                     "recipe_hash": only["recipe_hash"],
                     "preview": True}
            entry.update(extra or {})
            for key in omit:
                entry.pop(key, None)
            (root / "ledger.json").write_text(json.dumps({"unit": {"L1": entry}}))
            return {"failed_lines": 0, "failed_batches": [], "gate": {}}

        return root, only, plan, take, fake_run

    def run_review(self, directory, gate, *, extra_args=(), **fixture_changes):
        root, only, plan, take, fake_run = self.fixture(directory, **fixture_changes)
        printed = io.StringIO()
        with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                mock.patch("run.generate_dub.run_dub", side_effect=fake_run) as render, \
                mock.patch("run.audition._measure_takes", return_value=gate), \
                mock.patch("qa.listening_page.write_page", wraps=write_page), \
                contextlib.redirect_stdout(printed):
            code = main(["--speakers", "unit", "--count", "1", "--root", str(root),
                         "--production-review", *extra_args])
        return root, only, render, code, json.loads(printed.getvalue())

    def test_diagnostic_audition_carries_evidence_and_stays_unapprovable(self):
        from qa.signoff import ProductionDecisionStore
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root = Path(directory)
            only = line("L1")
            take = _take_path(root / "output", only["rel_path"])
            take.parent.mkdir(parents=True)
            take.write_bytes(b"diagnostic take")
            write_take_ledger(directory, "unit", "L1", take, self.MODEL)
            with mock.patch("run.generate_dub.plan_speaker",
                            return_value=plan_for([only], model_hash=self.MODEL)), \
                    mock.patch("qa.listening_page.write_page", wraps=write_page):
                self.assertEqual(main(["--speakers", "unit", "--count", "1", "--root",
                                       directory, "--skip-render"]), 0)
            header, record = self.sidecar(root)
            self.assertEqual(len(header), 21)
            self.assertEqual(header[16:], ("line_hash", "recipe_hash",
                                           "audition_only", "preview", "validation"))
            self.assertEqual(record["line_hash"], only["line_hash"])
            self.assertEqual(record["recipe_hash"], only["recipe_hash"])
            self.assertEqual(record["audition_only"], "true")
            self.assertEqual(record["preview"], "true")
            self.assertEqual(record["validation"], "unknown")
            with self.assertRaisesRegex(ValueError, "diagnostic-only"):
                ProductionDecisionStore(root / "decisions.tsv").append(
                    audition_dir=root, speaker="unit", line_id="L1", scope="recipe",
                    date="2026-10-28", verdict="accept", note="")

    def test_production_review_renders_through_the_production_encode_path(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root, only, render, code, printed = self.run_review(
                directory, self.measured(), extra_args=("--measure-takes",))
            self.assertEqual(code, 0)
            self.assertIs(render.call_args.kwargs["audition_only"], False)
            header, record = self.sidecar(root)
            self.assertEqual(record["audition_only"], "false")
            self.assertEqual(record["preview"], "true")
            self.assertEqual(record["validation"], "validated")
            self.assertTrue(printed["production_review"])
            self.assertIn("recipe decision only", printed["note"])
            self.assertIn("never approves a take or a model", printed["note"])
            self.assertIn("— production review (benchmark preview)",
                          (root / "listen.html").read_text(encoding="utf-8"))

    def test_validated_preview_supports_a_recipe_decision_but_not_a_take(self):
        from qa.signoff import ProductionDecisionStore
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root, only, render, code, printed = self.run_review(
                directory, self.measured())
            self.assertEqual(code, 0)
            record = root / "decisions.tsv"
            store = ProductionDecisionStore(record)
            row = store.append(audition_dir=root, speaker="unit", line_id="L1",
                               scope="recipe", date="2026-10-28", verdict="accept",
                               note="Recipe review")
            self.assertEqual(row["scope"], "recipe")
            self.assertEqual(row["recipe_hash"], only["recipe_hash"])
            with self.assertRaisesRegex(ValueError, "explicit preview"):
                store.append(audition_dir=root, speaker="unit", line_id="L1",
                             scope="take", date="2026-10-28", verdict="accept",
                             note="Take review")
            self.assertEqual([item["scope"] for item in
                              ProductionDecisionStore(record).rows()], ["recipe"])

    def test_forced_write_failure_blocks_a_recipe_decision(self):
        from qa.signoff import ProductionDecisionStore
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            root, only, render, code, printed = self.run_review(
                directory, self.measured(passed=False))
            self.assertEqual(code, 0)
            record = self.sidecar(root)[1]
            self.assertEqual(record["validation"], "forced-write-failed")
            with self.assertRaisesRegex(ValueError, "unvalidated or failed"):
                ProductionDecisionStore(root / "decisions.tsv").append(
                    audition_dir=root, speaker="unit", line_id="L1",
                    scope="recipe", date="2026-10-28", verdict="accept", note="")

    def test_production_review_and_skip_render_are_mutually_exclusive(self):
        with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
            with contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as raised:
                    main(["--speakers", "unit", "--production-review",
                          "--skip-render", "--root", directory])
        self.assertEqual(raised.exception.code, 2)

    def test_missing_or_disagreeing_ledger_recipe_hash_refuses_to_publish(self):
        cases = {"missing": {"omit": ("recipe_hash",)},
                 "disagreeing": {"extra": {"recipe_hash": "b" * 64}}}
        for label, changes in cases.items():
            with self.subTest(case=label):
                with tempfile.TemporaryDirectory(dir=ROOT / "thirdparty/tmp") as directory:
                    root, only, plan, take, fake_run = self.fixture(directory, **changes)
                    with mock.patch("run.generate_dub.plan_speaker", return_value=plan), \
                            mock.patch("run.generate_dub.run_dub",
                                       side_effect=fake_run), \
                            mock.patch("run.audition._measure_takes",
                                       return_value=self.measured()), \
                            mock.patch("qa.listening_page.write_page", wraps=write_page):
                        with self.assertRaises(RuntimeError) as raised:
                            main(["--speakers", "unit", "--count", "1", "--root",
                                  str(root), "--production-review"])
                    message = str(raised.exception)
                    self.assertIn("unit:L1", message)
                    self.assertIn("recipe_hash", message)
                    self.assertFalse((root / "listen.html").exists())


if __name__ == "__main__":
    unittest.main()
