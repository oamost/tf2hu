"""Split the RVC training sets of the nine mercenaries into a HUMAN and a ROBOT set (owner 2026-11-30).

The original sets mixed 25-50 % MvM robot clips (``vo/mvm/norm`` / ``vo/mvm/mght``) into every mercenary's voice:
the robot timbre leaked into the ordinary lines.  This writes ``rvc/dataset/<speaker>_human`` and
``rvc/dataset/<speaker>_robot`` (``train/`` + ``val/`` hardlinks to the existing clips, ``index.tsv``); training them
(``run.rvc_train <speaker>_human <speaker>_robot``) gives ``rvc/models/<speaker>_human|_robot``, which
``pipeline.rvc_batch`` then uses automatically (robot lines -> robot model, everything else -> human model).

    python -m run.rvc_split_datasets
"""
from __future__ import annotations

import csv
import os
from pathlib import Path

from common import paths

MERCS = ("demoman", "engineer", "heavy", "medic", "pyro", "scout", "sniper", "soldier", "spy")
ROBOT = ("vo/mvm/norm/", "vo/mvm/mght/")


def main() -> int:
    root = Path(paths.RVC_DATASET)
    for speaker in MERCS:
        src = root / speaker
        with (src / "index.tsv").open(encoding="utf-8", newline="") as fh:
            rows = list(csv.DictReader(fh, delimiter="\t"))
        for variant in ("human", "robot"):
            want = [r for r in rows if any(d in r["source_path"] for d in ROBOT) == (variant == "robot")]
            dst = root / f"{speaker}_{variant}"
            for split in ("train", "val"):
                (dst / split).mkdir(parents=True, exist_ok=True)
                for old in (dst / split).glob("*.wav"):
                    old.unlink()
            for r in want:
                link = dst / r["split"] / r["file"]
                os.link((src / r["split"] / r["file"]).resolve(), link)   # hardlink: rvc_train rejects symlinks
            with (dst / "index.tsv").open("w", encoding="utf-8", newline="") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()), delimiter="\t", lineterminator="\n")
                w.writeheader()
                w.writerows(want)
            minutes = sum(float(r["duration_sec"]) for r in want if r["split"] == "train") / 60
            print(f"{speaker}_{variant}: {sum(r['split'] == 'train' for r in want)} train / "
                  f"{sum(r['split'] == 'val' for r in want)} val clips, {minutes:.1f} min")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
