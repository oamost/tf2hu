"""Synthetic, CPU-only checks for the RVC launcher and log-only viewer."""

import hashlib
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "run"))
import rvc_status
import rvc_train


class RvcRunnerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / "thirdparty" / "tmp")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.datasets = self.base / "datasets"
        self.dataset = self.datasets / "scout"
        self.dataset.mkdir(parents=True)
        (self.dataset / "clip.wav").write_bytes(b"fake-audio")
        self.models = self.base / "models"
        self.log = self.base / "events.txt"

    def run_train(self, code, *extra):
        command = f'{sys.executable} -u -c {json.dumps(code)} {{speaker}} {{dataset}} {{output}}'
        return rvc_train.main(["scout", "--dataset-root", str(self.datasets),
                               "--model-root", str(self.models), "--log-path", str(self.log),
                               "--session", "test-session", "--command", command,
                               *extra])

    def test_progress_contract_and_success_provenance(self):
        code = ('import pathlib,sys; '
                'print("epoch: 1/2 loss_g: 1.5 loss_d: 2.25",flush=True); '
                'print("epoch 2/2 loss_g=0.5 loss_d=1",flush=True); '
                'pathlib.Path(sys.argv[3],"model.pth").write_bytes(b"weights")')
        self.assertEqual(self.run_train(code), 0)
        lines = self.log.read_text().splitlines()
        self.assertTrue(any('stage=train epoch=1 total_epochs=2 loss_g=1.5 loss_d=2.25' in x for x in lines))
        self.assertTrue(any('stage=train epoch=2 total_epochs=2 loss_g=0.5 loss_d=1' in x for x in lines))
        self.assertTrue(any('stage=done' in x and 'exit_code=0' in x for x in lines))
        for line in lines:
            self.assertRegex(line, r'^\[\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00\] \[test-session\] \[RVC\] \[(INFO|WARN|ERROR)\] event=\w+ speaker=scout stage=(preprocess|feature|train|index|done|failed) epoch=\d+ total_epochs=\d+ loss_g=(-|\d+(?:\.\d+)?) loss_d=(-|\d+(?:\.\d+)?) elapsed_s=\d+ eta_s=(-|\d+) vram_mib=(-|\d+) detail=')
        provenance = json.loads((self.models / 'scout' / 'provenance.txt').read_text())
        self.assertEqual(provenance['model_hash'], hashlib.sha256(b'weights').hexdigest())
        self.assertIn('dataset_hash', provenance)
        self.assertEqual({p.relative_to(self.base).as_posix() for p in self.base.rglob('*') if p.is_file()},
                         {'datasets/scout/clip.wav', 'models/scout/model.pth',
                          'models/scout/provenance.txt', 'events.txt'})

    def test_resume_skip_and_force(self):
        code = 'import pathlib,sys; pathlib.Path(sys.argv[3],"model.pth").write_bytes(b"weights")'
        self.assertEqual(self.run_train(code), 0)
        self.assertEqual(self.run_train('import sys;sys.exit(4)'), 0)
        self.assertEqual(self.run_train('import sys;sys.exit(4)', '--force'), 4)
        self.assertIn('event=skip', self.log.read_text())
        self.assertIn('stage=failed', self.log.read_text())

    def test_failure_and_silent_heartbeat_without_fake_epochs(self):
        code = 'import time,sys; time.sleep(0.15); sys.exit(7)'
        original = rvc_train.HEARTBEAT_SECONDS
        rvc_train.HEARTBEAT_SECONDS = 0.05
        self.addCleanup(setattr, rvc_train, 'HEARTBEAT_SECONDS', original)
        self.assertEqual(self.run_train(code), 7)
        lines = self.log.read_text().splitlines()
        self.assertTrue(any('event=heartbeat' in x for x in lines))
        self.assertIn('exit_code=7', lines[-1])
        self.assertIn('stage=failed', lines[-1])
        self.assertFalse(any('stage=train' in x for x in lines))

    def test_failure_keeps_the_childs_last_line_for_diagnosis(self):
        code = ('import sys; print("torch.OutOfMemoryError: CUDA out of memory"); '
                'sys.exit(1)')
        self.assertEqual(self.run_train(code), 1)
        line = self.log.read_text().splitlines()[-1]
        self.assertIn('exit_code=1', line)
        self.assertIn('last=torch.OutOfMemoryError: CUDA out of memory', line)

    def test_failure_prefers_the_exception_over_a_trailing_wrapper_message(self):
        """A wrapper's final line must not hide the reason the child died.

        RVC's step adapter prints the child traceback and then exits with its own
        ``training failed with N``, so keeping only the last line recorded a
        useless detail and made a GPU OOM look like an unexplained exit.
        """
        code = ('import sys; '
                'print("Traceback (most recent call last):", flush=True); '
                'print("torch.OutOfMemoryError: CUDA out of memory. Tried to allocate 16.00 MiB", flush=True); '
                'print("training failed with 1", flush=True); '
                'sys.exit(1)')
        self.assertEqual(self.run_train(code), 1)
        line = self.log.read_text().splitlines()[-1]
        self.assertIn('last=torch.OutOfMemoryError: CUDA out of memory', line)
        self.assertNotIn('training failed with 1', line)

    def test_failure_without_an_exception_line_keeps_the_last_output(self):
        code = 'import sys; print("building index", flush=True); sys.exit(3)'
        self.assertEqual(self.run_train(code), 3)
        self.assertIn('last=building index', self.log.read_text().splitlines()[-1])

    def test_refuse_default_and_dry_run_without_model_writes(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaisesRegex(SystemExit, '2'):
            rvc_train.main(['scout', '--dataset-root', str(self.datasets),
                            '--model-root', str(self.models), '--log-path', str(self.log)])
        self.assertFalse(self.models.exists())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(self.run_train('import sys;sys.exit(99)', '--dry-run'), 0)
        self.assertFalse(self.models.exists())

    def test_stderr_stage_and_missing_weight_are_not_success(self):
        code = ('import sys; print("stage=feature",file=sys.stderr,flush=True); '
                'print("epoch 1/4",file=sys.stderr,flush=True)')
        self.assertEqual(self.run_train(code), 1)
        text = self.log.read_text()
        self.assertIn('stage=feature', text)
        self.assertIn('stage=train epoch=1 total_epochs=4 loss_g=- loss_d=-', text)
        self.assertIn('detail=exit_code=1 missing_exported_weight', text)
        self.assertFalse((self.models / 'scout' / 'provenance.txt').exists())

    def test_multiple_speakers_sequential_and_log_is_appended(self):
        (self.datasets / 'heavy').mkdir()
        (self.datasets / 'heavy' / 'clip.wav').write_bytes(b'other')
        self.log.write_text('[other] keep this line\n')
        code = ('import pathlib,sys; '
                'pathlib.Path(sys.argv[3],"model.pth").write_bytes(sys.argv[1].encode())')
        command = f'{sys.executable} -u -c {json.dumps(code)} {{speaker}} {{dataset}} {{output}}'
        self.assertEqual(rvc_train.main(['scout', 'heavy', '--dataset-root', str(self.datasets),
                                         '--model-root', str(self.models), '--log-path', str(self.log),
                                         '--command', command]), 0)
        lines = self.log.read_text().splitlines()
        self.assertEqual(lines[0], '[other] keep this line')
        self.assertLess(next(i for i, line in enumerate(lines) if 'speaker=scout stage=done' in line),
                        next(i for i, line in enumerate(lines) if 'speaker=heavy stage=preprocess' in line))
        self.assertEqual((self.models / 'heavy' / 'model.pth').read_bytes(), b'heavy')

    def test_vram_sampler_attributes_only_the_child_tree(self):
        query = [sys.executable, '-c', "print('1, 20480')"]
        sampler = rvc_train.VramSampler(query, 0.1, lambda: {1})
        sampler.start()
        time.sleep(0.35)
        self.assertEqual(sampler.stop(), 20480)
        unrelated = rvc_train.VramSampler(query, 0.1, lambda: {999})
        unrelated.start()
        time.sleep(0.35)
        self.assertIsNone(unrelated.stop())
        broken = rvc_train.VramSampler(['/nonexistent/nvidia-smi'], 0.1, lambda: {1})
        broken.start()
        self.assertIsNone(broken.stop())
        self.assertIn(os.getpid(), rvc_train.process_tree(os.getpid()))

    def test_vram_peak_reaches_provenance_and_shortfall_warns(self):
        class StubSampler:
            def __init__(self, *args, **kwargs):
                self.current = 1024
                self.peak = 1024

            def start(self):
                pass

            def stop(self):
                return self.peak

        original = rvc_train.VramSampler
        rvc_train.VramSampler = StubSampler
        self.addCleanup(setattr, rvc_train, 'VramSampler', original)
        code = 'import pathlib,sys; pathlib.Path(sys.argv[3],"model.pth").write_bytes(b"weights")'
        self.assertEqual(self.run_train(code, '--min-vram-mib', '20480'), 0)
        text = self.log.read_text()
        self.assertIn('vram_mib=1024', text)
        self.assertIn('peak_vram_mib=1024', text)
        self.assertIn('[WARN] event=vram_shortfall', text)
        self.assertIn('min_vram_mib=20480', text)
        provenance = json.loads((self.models / 'scout' / 'provenance.txt').read_text())
        self.assertEqual(provenance['peak_vram_mib'], 1024)

    def test_unavailable_vram_query_never_fails_the_run(self):
        code = 'import pathlib,sys; pathlib.Path(sys.argv[3],"model.pth").write_bytes(b"weights")'
        self.assertEqual(self.run_train(code, '--vram-query', 'false'), 0)
        text = self.log.read_text()
        self.assertIn('vram_mib=-', text)
        self.assertIn('peak_vram_mib=-', text)
        self.assertNotIn('vram_shortfall', text)

    def test_parallel_workers_overlap_and_report_both(self):
        for name, payload in (('heavy', b'heavy'), ('medic', b'medic')):
            (self.datasets / name).mkdir()
            (self.datasets / name / 'clip.wav').write_bytes(payload)
        code = ('import pathlib,sys,time; time.sleep(0.3); '
                'pathlib.Path(sys.argv[3],"model.pth").write_bytes(sys.argv[1].encode())')
        command = f'{sys.executable} -u -c {json.dumps(code)} {{speaker}} {{dataset}} {{output}}'
        started = time.monotonic()
        self.assertEqual(rvc_train.main(['heavy', 'medic', '--dataset-root', str(self.datasets),
                                         '--model-root', str(self.models), '--log-path', str(self.log),
                                         '--command', command, '--workers', '2']), 0)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.55)
        text = self.log.read_text()
        for speaker in ('heavy', 'medic'):
            self.assertIn(f'speaker={speaker} stage=done', text)
            self.assertTrue((self.models / speaker / 'provenance.txt').is_file())

    def test_parallel_workers_surface_a_failure(self):
        for name in ('heavy', 'medic'):
            (self.datasets / name).mkdir()
            (self.datasets / name / 'clip.wav').write_bytes(name.encode())
        code = ('import pathlib,sys; '
                'pathlib.Path(sys.argv[3],"model.pth").write_bytes(b"w") if sys.argv[1]=="heavy" else sys.exit(5)')
        command = f'{sys.executable} -u -c {json.dumps(code)} {{speaker}} {{dataset}} {{output}}'
        self.assertEqual(rvc_train.main(['heavy', 'medic', '--dataset-root', str(self.datasets),
                                         '--model-root', str(self.models), '--log-path', str(self.log),
                                         '--command', command, '--workers', '2']), 5)

    def test_status_stale_and_empty_unrelated_log(self):
        self.assertEqual(rvc_status.snapshot(self.log), 'No RVC training updates.')
        self.log.write_text('[unrelated] hello\n')
        self.assertEqual(rvc_status.snapshot(self.log), 'No RVC training updates.')
        old = (datetime.now(timezone.utc) - timedelta(seconds=125)).isoformat(timespec='seconds')
        self.log.write_text(f'[{old}] [session] [RVC] [INFO] event=progress speaker=scout stage=train epoch=3 total_epochs=10 loss_g=1.2 loss_d=0.3 elapsed_s=50 eta_s=116 detail=epoch\n')
        view = rvc_status.snapshot(self.log)
        for text in ('scout', 'STALE', 'train', '3/10', '1.2', '0.3', '50s', '116s'):
            self.assertIn(text, view)
        now = datetime.now(timezone.utc).isoformat(timespec='seconds')
        with self.log.open('a') as sink:
            sink.write(f'[{now}] [session] [RVC] [INFO] event=finish speaker=heavy stage=done epoch=4 total_epochs=4 loss_g=0.1 loss_d=0.2 elapsed_s=90 eta_s=0 vram_mib=20480 detail=exit_code=0 peak_vram_mib=23011\n')
        view = rvc_status.snapshot(self.log)
        self.assertIn('vram=20480MiB', view)
        self.assertIn('peak=23011MiB', view)
        self.assertIn('scout', view)
        self.assertEqual({p.name for p in self.base.iterdir()}, {'datasets', 'events.txt'})


if __name__ == '__main__':
    unittest.main()
