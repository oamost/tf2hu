"""Synthetic, CPU-only checks for the RVC launcher and log-only viewer."""

import hashlib
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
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
            self.assertRegex(line, r'^\[\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00\] \[test-session\] \[RVC\] \[(INFO|ERROR)\] event=\w+ speaker=scout stage=(preprocess|feature|train|index|done|failed) epoch=\d+ total_epochs=\d+ loss_g=(-|\d+(?:\.\d+)?) loss_d=(-|\d+(?:\.\d+)?) elapsed_s=\d+ eta_s=(-|\d+) detail=')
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

    def test_status_stale_and_empty_unrelated_log(self):
        self.assertEqual(rvc_status.snapshot(self.log), 'No RVC training updates.')
        self.log.write_text('[unrelated] hello\n')
        self.assertEqual(rvc_status.snapshot(self.log), 'No RVC training updates.')
        old = (datetime.now(timezone.utc) - timedelta(seconds=125)).isoformat(timespec='seconds')
        self.log.write_text(f'[{old}] [session] [RVC] [INFO] event=progress speaker=scout stage=train epoch=3 total_epochs=10 loss_g=1.2 loss_d=0.3 elapsed_s=50 eta_s=116 detail=epoch\n')
        view = rvc_status.snapshot(self.log)
        for text in ('scout', 'STALE', 'train', '3/10', '1.2', '0.3', '50s', '116s'):
            self.assertIn(text, view)
        self.assertEqual({p.name for p in self.base.iterdir()}, {'datasets', 'events.txt'})


if __name__ == '__main__':
    unittest.main()
