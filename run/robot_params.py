"""RVC parameters of the robot models (``state/rvc_params/<speaker>_robot.json``): the human file with the pitch
re-estimated by RMVPE from the ROBOT originals (``vo/mvm/norm``) against the TTS takes of the robot lines.

    thirdparty/rvc_env/bin/python -m run.robot_params
"""
from __future__ import annotations

import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import paths  # noqa: E402
from run.pitch_plan import _f0  # noqa: E402
from run.rvc_split_datasets import MERCS  # noqa: E402
from run.tts_batch import output_path, read_rows  # noqa: E402


def main() -> int:
    import numpy as np
    table = read_rows(paths.STATE / "lines.tsv")
    with ProcessPoolExecutor(6) as pool:
        for spk in MERCS:
            rows = [r for r in table if r["speaker"] == spk and r.get("rule") == "tts" and "vo/mvm/norm/" in r["path"]][:40]
            en = [str(paths.INPUT / r["path"]) for r in rows if (paths.INPUT / r["path"]).is_file()]
            tts = [str(output_path(spk, r["path"])) for r in rows if output_path(spk, r["path"]).is_file()]
            if not en or not tts:
                continue
            med = lambda files: float(np.median(np.concatenate(list(pool.map(_f0, files)))))
            f_en, f_tts = med(en), med(tts)
            base = json.loads((paths.STATE / "rvc_params" / f"{spk}.json").read_text(encoding="utf-8"))
            base["pitch"] = max(-12, min(12, int(round(12 * math.log2(f_en / f_tts)))))
            (paths.STATE / "rvc_params" / f"{spk}_robot.json").write_text(json.dumps(base, indent=2) + "\n", encoding="utf-8")
            print(f"{spk}_robot: EN robot {f_en:.0f} Hz, TTS {f_tts:.0f} Hz -> pitch {base['pitch']}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
