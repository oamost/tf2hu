import os
import subprocess
import unittest
from pathlib import Path

from pipeline import rvc_convert


class SeedAdapterTests(unittest.TestCase):
    def test_seeded_adapter_repeats_and_forwards_arguments_and_exit_status(self):
        # Keep the venv entrypoint symlink: resolve() points at the base Python,
        # which cannot see the isolated RVC environment's site-packages.
        python = rvc_convert.DEFAULT_RVC_PYTHON
        if not python.is_file():
            self.skipTest("RVC Python environment is unavailable")
        root = rvc_convert.ROOT
        scratch = root / "thirdparty/tmp/rvc-seed-test"
        scratch.mkdir(parents=True, exist_ok=True)
        target = scratch / "synthetic_cli.py"
        target.write_text(
            "import random, sys, numpy as np, torch\n"
            "print(repr((random.random(), float(np.random.rand()), "
            "float(torch.rand(1).item()), sys.argv[1:])))\n"
            "raise SystemExit(int(sys.argv[1]))\n", encoding="utf-8")
        command = [str(python), str(root / "pipeline/rvc_seed.py"), str(target),
                   "--seed", "42", "7", "forwarded"]
        env = dict(os.environ, CUDA_VISIBLE_DEVICES="", PYTHONDONTWRITEBYTECODE="1",
                   TMPDIR=str(root / "thirdparty/tmp"))
        runs = [subprocess.run(command, env=env, text=True, capture_output=True)
                for _ in range(2)]
        other = subprocess.run(command[:command.index("42")] + ["43"] + command[command.index("42") + 1:],
                               env=env, text=True, capture_output=True)
        self.assertEqual(runs[0].returncode, 7, runs[0].stderr)
        self.assertEqual(runs[0].stdout, runs[1].stdout)
        self.assertNotEqual(runs[0].stdout, other.stdout)
        self.assertIn("['7', 'forwarded']", runs[0].stdout)
        self.assertEqual(runs[0].stderr, "")


if __name__ == "__main__":
    unittest.main()
