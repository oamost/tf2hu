from __future__ import annotations

import csv
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import wave
from unittest import mock

from mapping import reference_set
from run import spike_drama3


ROOT = Path(__file__).resolve().parents[1]


class ReferenceSetTests(unittest.TestCase):
    def test_accent_requests_use_subtle_and_strong_on_identical_paired_inputs(self):
        from qa.accent_directions import experiment_manifest
        requests, metadata = reference_set.build_spike_requests(
            out_dir="out", include_sensitivity=False, include_variance=False)
        frozen_refs = {
            speaker: reference_set.references_for(speaker)
            for speaker in reference_set.PRODUCTION_SPEAKERS
        }
        paired = {}
        for request, row in zip(requests, metadata):
            if row["arm"].startswith("accent_ab_"):
                paired.setdefault(row["line_id"], {})[row["arm"]] = (request, row)
        self.assertEqual(set(paired), {trial.line_id for trial in experiment_manifest()})
        for trial in experiment_manifest():
            baseline, bmeta = paired[trial.line_id]["accent_ab_baseline"]
            treatment, tmeta = paired[trial.line_id]["accent_ab_treatment"]
            with self.subTest(line_id=trial.line_id):
                self.assertEqual(baseline.text, treatment.text)
                self.assertEqual(baseline.tags, treatment.tags)
                self.assertEqual(baseline.references, treatment.references)
                self.assertEqual(baseline.references, frozen_refs[trial.speaker])
                self.assertEqual(baseline.sampling, treatment.sampling)
                self.assertEqual(baseline.sampling.seed, 42)
                self.assertEqual(baseline.prompt, trial.baseline)
                self.assertEqual(treatment.prompt, trial.treatment)
                self.assertEqual(bmeta["seed"], tmeta["seed"])

    def test_accent_pair_rejects_a_reference_matching_its_target_source(self):
        from qa.accent_directions import experiment_manifest
        from pipeline.synthesis_request import Reference

        trial = experiment_manifest()[0]
        input_root = ROOT / "input"
        target_clip = next(row["path"] for row in
                           reference_set._translation_rows(trial.speaker).values()
                           if row["id"] == trial.line_id)
        target = input_root / "sound" / "vo" / target_clip
        with mock.patch.object(
                reference_set, "references_for",
                return_value=(Reference(audio_path=str(target), text="target words"),)):
            with self.assertRaisesRegex(ValueError, "accent A/B reference overlaps target"):
                reference_set.build_spike_requests(
                    out_dir="out", input_root=input_root,
                    include_sensitivity=False, include_variance=False)

    def test_frozen_reference_packs_and_prefix_invariance(self):
        self.assertEqual(len(reference_set.PRODUCTION_SPEAKERS), 18)
        for speaker in reference_set.PRODUCTION_SPEAKERS:
            clips = reference_set.select_reference_clips(speaker)
            self.assertEqual(len(clips), 5, speaker)
            self.assertEqual(reference_set.references_for(speaker, 1),
                             reference_set.references_for(speaker, 5)[:1])
            self.assertEqual(reference_set.references_for(speaker, 3),
                             reference_set.references_for(speaker, 5)[:3])
            for clip in clips:
                self.assertTrue(Path(clip.audio_path).is_file(), clip.audio_path)
                self.assertTrue(clip.text.strip())
                self.assertNotIn('[', clip.text)
                self.assertNotIn(']', clip.text)
        self.assertEqual(reference_set.select_reference_clips('hhh'), ())
        self.assertEqual(reference_set.select_reference_clips('monoculus'), ())

    def test_references_do_not_overlap_evaluation_manifest(self):
        with (ROOT / 'mapping/listening_samples.tsv').open(encoding='utf-8', newline='') as f:
            evaluation = {row['id'] for row in csv.DictReader(f, delimiter='\t')}
        for clips in reference_set.all_reference_packs().values():
            self.assertFalse(evaluation.intersection(c.clip_id for c in clips))

    def test_stimuli_cover_all_owners_with_expected_modes(self):
        stimuli = reference_set.spike_stimuli()
        self.assertEqual(len(stimuli), 83)
        self.assertEqual(sum(s.mode == 'synthesize' for s in stimuli), 61)
        self.assertEqual(sum(s.mode == 'carry' for s in stimuli), 22)
        self.assertEqual({s.speaker for s in stimuli},
                         set(reference_set.PRODUCTION_SPEAKERS) | {'hhh', 'monoculus'})
        self.assertTrue(all(any(s.speaker == speaker and s.mode == 'synthesize'
                                for s in stimuli)
                            for speaker in reference_set.PRODUCTION_SPEAKERS))

    def test_builder_emits_valid_requests_for_every_arm(self):
        requests, metadata = reference_set.build_spike_requests(out_dir='out')
        self.assertEqual(len(requests), len(metadata))
        self.assertTrue(requests)
        for request in requests:
            self.assertEqual(request.problems(), [], request.line_id)
        arms = {row['arm'] for row in metadata}
        self.assertEqual(arms, {'t39_listening', 'ref_sensitivity', 'take_variance',
                                'accent_ab_baseline', 'accent_ab_treatment'})

    def test_invalid_speaker_and_count_are_rejected(self):
        with self.assertRaisesRegex(KeyError, 'unknown speaker'):
            reference_set.select_reference_clips('unknown')
        with self.assertRaises(ValueError):
            reference_set.select_reference_clips('scout', count=0)

    def test_merasmus_reference_pack_excludes_bombinomicon_speech(self):
        clips = reference_set.select_reference_clips('merasmus', 5)
        self.assertEqual(len(clips), 5)
        self.assertFalse(any('sf12_bcon' in clip.clip_id.lower() for clip in clips))

    def test_bombinomicon_line_routes_to_its_real_voice(self):
        target = 'halloween_merasmus/sf12_bcon_headbomb44.mp3'
        self.assertEqual(reference_set.voice_owner_for_path(target, 'merasmus'),
                         'bombinomicon')
        self.assertEqual(reference_set.voice_owner_for_path('medic_yes01.mp3', 'medic'),
                         'medic')
        self.assertEqual(reference_set.voice_owner_for_path(target.upper(), 'merasmus'),
                         'bombinomicon')
        refs = reference_set.references_for_line('merasmus', path=target)
        self.assertEqual(len(refs), 3)
        self.assertEqual(refs, reference_set.references_for_line('bombinomicon', path=target))
        self.assertTrue(all('sf12_bcon' not in ref.audio_path.lower() for ref in refs))
        self.assertTrue(all(target not in ref.audio_path for ref in refs))
        self.assertTrue(all(Path(ref.audio_path).is_file() for ref in refs))

    def test_delivery_classification_respects_precedence_and_variants(self):
        classify = reference_set.classify_delivery_register
        self.assertEqual(classify('diabolical laughter; announcement, ominous',
                                  '[laughs]', 'mvm_mann_up_mode15.mp3'),
                         ('laughter_nonverbal', 'base'))
        self.assertEqual(classify('shouted, full voice', '[whispering]',
                                  'mvm/mght/medic.mp3'),
                         ('battlecry_shout', 'mvm_giant'))
        self.assertEqual(classify('urgent', '', 'mvm/norm/scout.mp3'),
                         ('urgent_clipped', 'mvm_normal'))
        self.assertEqual(classify('flat', '', 'compmode/cm_admin.mp3'),
                         ('flat_neutral', 'compmode'))
        self.assertEqual(classify('', '[whispering]', 'scout_battlecry01.mp3'),
                         ('story_whisper', 'base'))

    def test_register_selector_prioritizes_laughter_and_excludes_target(self):
        target = 'mvm_mann_up_mode15.mp3'  # ADMIN-0726
        clips = reference_set.select_register_reference_clips(
            'administrator', delivery='diabolical laughter; announcement, ominous',
            tags='[laughs]', path=target)
        self.assertEqual(len(clips), 3)
        self.assertEqual(clips, reference_set.select_register_reference_clips(
            'administrator', delivery='diabolical laughter; announcement, ominous',
            tags='[laughs]', path=target))
        self.assertEqual([clip.clip_id for clip in clips], [
            'killstreak/announcer_ks_13.mp3',
            'killstreak/announcer_ks_18.mp3',
            'killstreak/announcer_ks_08.mp3',
        ])
        self.assertNotIn(target, {clip.clip_id for clip in clips})
        self.assertEqual(len({clip.clip_id for clip in clips}), 3)

    def test_register_selector_keeps_mvm_variants_and_explicit_register(self):
        for variant, target, expected in (
            ('norm', 'mvm/norm/scout_mvm_misc02.mp3',
             'mvm/norm/scout_mvm_standonthepoint01.mp3'),
            ('mght', 'mvm/mght/scout_mvm_m_misc02.mp3',
             'mvm/mght/scout_mvm_m_standonthepoint01.mp3'),
        ):
            with self.subTest(variant=variant):
                clips = reference_set.select_register_reference_clips(
                    'scout', register='battlecry_shout', path=target)
                self.assertEqual(clips[0].clip_id, expected)
                self.assertTrue(all(clip.clip_id.startswith(f'mvm/{variant}/')
                                    for clip in clips))
                self.assertNotIn(target, {clip.clip_id for clip in clips})
        with self.assertRaisesRegex(ValueError, 'unknown delivery register'):
            reference_set.select_register_reference_clips('scout', register='invalid')

    def test_register_selector_covers_every_production_speaker(self):
        for speaker in reference_set.PRODUCTION_SPEAKERS:
            target = ('bot_worker/tinybot_crosspaths_03.mp3' if speaker == 'bot_worker'
                      else reference_set.select_reference_clips(speaker, 1)[0].clip_id)
            with self.subTest(speaker=speaker):
                clips = reference_set.select_register_reference_clips(
                    speaker, delivery='flat', path=target)
                self.assertEqual(len(clips), 3)
                self.assertEqual(len({clip.clip_id for clip in clips}), 3)
                self.assertNotIn(target, {clip.clip_id for clip in clips})
                self.assertTrue(all(clip.speaker == speaker for clip in clips))
                self.assertTrue(all(Path(clip.audio_path).is_file() for clip in clips))
        worker = reference_set.select_register_reference_clips(
            'bot_worker', delivery='flat', path='bot_worker/tinybot_crosspaths_03.mp3')
        self.assertEqual({clip.clip_id for clip in worker},
                         {clip.clip_id for clip in reference_set.select_reference_clips(
                             'bot_worker', count=3)})


class ReferenceIndependenceTests(unittest.TestCase):
    """Small source-backed fixtures: no audio generation or external models."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.input_root = Path(self.temp.name) / "input"
        self.base = self.input_root / "sound" / "vo"
        self.base.mkdir(parents=True)
        self.rows = []
        for index in range(9):
            clip_id = f"scout_{index:02}.mp3"
            (self.base / clip_id).write_bytes(f"recording-{index}".encode())
            self.rows.append({
                "id": clip_id, "speaker": "scout", "verdict": "translate",
                "english": f"Reference dialogue for scout line {index}",
                "seconds": str(2.0 + index * 0.2), "source": "sound_script",
            })
        self.patches = [
            mock.patch.object(reference_set, "_catalogue", return_value=tuple(self.rows)),
            mock.patch.object(reference_set, "_evaluation_ids", return_value=frozenset()),
            mock.patch.object(reference_set, "_source_aliases", return_value={}),
            mock.patch.object(reference_set, "_translation_rows", return_value={}),
        ]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)

    def pack(self, count=3):
        return reference_set.select_reference_clips(
            "scout", count=count, input_root=self.input_root)

    def test_default_references_keep_unchanged_pack_unless_target_overlaps(self):
        baseline = tuple(reference_set.Reference(clip.audio_path, clip.text)
                         for clip in self.pack())
        (self.base / "an_unrelated_target.mp3").write_bytes(b"unique-target-content")
        unaffected = reference_set.exclude_target_references(
            "scout", target_path="an_unrelated_target.mp3", references=baseline,
            input_root=self.input_root)
        self.assertIs(unaffected, baseline)
        target = Path(baseline[1].audio_path)
        actual = reference_set.exclude_target_references(
            "scout", target_path=target.as_posix(),
            references=baseline, input_root=self.input_root)
        self.assertEqual(len(actual), 3)
        self.assertNotIn(target.name, {Path(ref.audio_path).name for ref in actual})
        self.assertEqual(actual, reference_set.exclude_target_references(
            "scout", target_path=target.as_posix(),
            references=tuple(reference_set.Reference(c.audio_path, c.text)
                             for c in baseline), input_root=self.input_root))

    def test_aliases_and_unlisted_equal_content_are_not_selected(self):
        baseline = self.pack()
        target = baseline[0].clip_id
        alias = baseline[1].clip_id
        duplicate = baseline[2].clip_id
        (self.base / duplicate).write_bytes((self.base / target).read_bytes())
        with mock.patch.object(reference_set, "_source_aliases", return_value={
                target: frozenset((target, alias)),
                alias: frozenset((target, alias))}):
            selected = reference_set.select_reference_clips(
                "scout", 3, input_root=self.input_root, exclude_target=target)
            self.assertEqual(len(selected), 3)
            self.assertFalse({target, alias, duplicate}.intersection(
                clip.clip_id for clip in selected))
            self.assertEqual(selected, reference_set.select_reference_clips(
                "scout", 3, input_root=self.input_root, exclude_target=target))

    def test_delivery_matched_selector_excludes_raw_duplicate_and_alias(self):
        target = "target_not_in_catalogue.mp3"
        first = self.pack()[0].clip_id
        (self.base / target).write_bytes((self.base / first).read_bytes())
        selected = reference_set.select_register_reference_clips(
            "scout", path=target, count=3, input_root=self.input_root)
        self.assertEqual(len(selected), 3)
        self.assertNotIn(first, {clip.clip_id for clip in selected})

    def test_sparse_speaker_fails_instead_of_reusing_the_target(self):
        sparse = self.rows[:3]
        with mock.patch.object(reference_set, "_catalogue", return_value=tuple(sparse)):
            baseline = self.pack()
            with self.assertRaisesRegex(ValueError, "independent reference clips"):
                reference_set.select_reference_clips(
                    "scout", 3, input_root=self.input_root,
                    exclude_target=baseline[0].clip_id)

    def test_missing_target_audio_cannot_claim_independence(self):
        with self.assertRaises(FileNotFoundError):
            reference_set.select_reference_clips(
                "scout", 3, input_root=self.input_root,
                exclude_target="absent_target.mp3")


class GpuGateTests(unittest.TestCase):
    def fake_runner(self, query_output='', info_output='NVIDIA, 24576, 1000, 23576',
                    query_code=0, info_code=0):
        def run(command, **kwargs):
            if '--query-compute-apps=' in ' '.join(command):
                return subprocess.CompletedProcess(command, query_code, query_output, '')
            return subprocess.CompletedProcess(command, info_code, info_output, '')
        return run

    def with_log(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT / 'bin/staging')
        self.addCleanup(temp.cleanup)
        return Path(temp.name) / 'spike.log'

    def test_compute_contender_refused_logged_with_identity_and_vram(self):
        log = self.with_log()
        with self.assertRaises(RuntimeError) as caught:
            spike_drama3.check_gpu_exclusive(
                runner=self.fake_runner('12345, 18230, python3\n'), self_pid=5,
                log_path=log, session='test')
        message = str(caught.exception)
        for token in ('12345', 'python3', '18230'):
            self.assertIn(token, message)
        self.assertIn('[SPIKE] [FAIL]', log.read_text())

    def test_display_over_limit_and_command_failure_are_refused(self):
        log = self.with_log()
        with self.assertRaises(RuntimeError):
            spike_drama3.check_gpu_exclusive(
                runner=self.fake_runner('939, 1024, /usr/bin/kwin_wayland\n'),
                self_pid=5, log_path=log, session='test')
        with self.assertRaises(RuntimeError):
            spike_drama3.check_gpu_exclusive(
                runner=self.fake_runner(query_code=1), self_pid=5,
                log_path=log, session='test')

    def test_allowlisted_display_or_empty_process_list_passes(self):
        for output in ('939, 218, /usr/bin/kwin_wayland\n', ''):
            result = spike_drama3.check_gpu_exclusive(
                runner=self.fake_runner(output), self_pid=5,
                log_path=self.with_log(), session='test')
            self.assertTrue(result['clean'])
            self.assertEqual(result['device_name'], 'NVIDIA')

    def test_capacity_gate_allows_desktop_residents_with_enough_free_vram(self):
        log = self.with_log()
        result = spike_drama3.check_gpu_capacity(
            min_free_mib=20000,
            runner=self.fake_runner('939, 297, /usr/bin/kwin_wayland\n'
                                    '136193, 657, /usr/lib/electron42/electron\n'),
            self_pid=5, log_path=log, session='test')
        self.assertTrue(result['clean'])
        self.assertFalse(result['exclusive'])
        self.assertEqual(result['free_mib'], 23576)
        self.assertEqual(len(result['residents']), 2)
        self.assertIn('[SPIKE] [INFO]', log.read_text())

    def test_capacity_gate_refuses_when_free_vram_is_insufficient(self):
        log = self.with_log()
        with self.assertRaises(RuntimeError) as caught:
            spike_drama3.check_gpu_capacity(
                min_free_mib=20000,
                runner=self.fake_runner('12345, 18230, python3\n',
                                        info_output='NVIDIA, 24576, 20000, 4576'),
                self_pid=5, log_path=log, session='test')
        self.assertIn('4576', str(caught.exception))
        self.assertIn('[SPIKE] [FAIL]', log.read_text())


class SpikeReportTests(unittest.TestCase):
    @staticmethod
    def fake_runner(command, **kwargs):
        if '-i' in command and command[-1] == '-':
            return subprocess.CompletedProcess(command, 0, array_sine(), b'')
        if '-i' in command and command[-1] != '-':
            output = Path(command[-1])
            output.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(output), 'wb') as wav:
                wav.setnchannels(1); wav.setsampwidth(2); wav.setframerate(16000)
                wav.writeframes(array_sine())
            return subprocess.CompletedProcess(command, 0, '', '')
        if '--request-sequence' not in command:
            return subprocess.CompletedProcess(command, 0, '1000\n', '')
        sequence = json.loads(Path(command[command.index('--request-sequence') + 1]).read_text())
        for request in sequence:
            output = Path(command[command.index('--out-dir') + 1]) / f"{request['id']}.wav"
            output.parent.mkdir(parents=True, exist_ok=True)
            with wave.open(str(output), 'wb') as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                frames = array_sine()
                wav.writeframes(frames)
        return subprocess.CompletedProcess(command, 0, '\n'.join(
            f"request id={request['id']} reached_limit=false" for request in sequence), '')

    def test_mocked_run_produces_full_report_and_blind_manifest(self):
        temp = tempfile.TemporaryDirectory(dir=ROOT / 'bin/staging')
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        # The spike uses only a single T3.9 line in this test; other arms stay enabled.
        result = spike_drama3.run_spike(
            out_dir=base / 'audio', report_out=base / 'report.json',
            accent_manifest_out=base / 'accent.tsv', limit_t39=1,
            skip_gpu_check=False, gpu_check={"clean": True, "device_name": "fake",
                                             "total_mib": 24000, "baseline_used_mib": 500,
                                             "free_mib": 23500, "display_processes": []},
            runner=self.fake_runner)
        for section in ('gpu_clean_at_start', 'vram', 'rtf', 't39_speakers',
                        'ref_sensitivity', 'take_variance', 'accent_ab'):
            self.assertIn(section, result)
        self.assertEqual(len(result['t39_speakers']), 20)
        self.assertEqual(sum(row.get('carried_count', 0)
                             for row in result['t39_speakers'].values()), 22)
        self.assertEqual(result['accent_ab']['paired_trials'], 40)
        self.assertTrue((base / 'report.json').is_file())
        with (base / 'accent.tsv').open(encoding='utf-8') as f:
            rows = list(csv.DictReader(f, delimiter='\t'))
        self.assertEqual(len(rows), 40)
        self.assertTrue(all(row['A'] and row['B'] for row in rows))
        key = result['accent_ab']['key']
        for row in rows:
            expected = 'baseline_first' if int(hashlib.sha256(
                row['line_id'].encode()).hexdigest(), 16) % 2 == 0 else 'treatment_first'
            self.assertEqual(key[row['line_id']], expected)


def array_sine():
    import array
    return array.array('h', (int(8000 * math.sin(2 * math.pi * 440 * i / 16000))
                             for i in range(3200))).tobytes()


if __name__ == '__main__':
    unittest.main()
