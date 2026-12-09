"""Pipeline v3 candidate ranking (a suggestion only; the owner chooses on the dashboard).

Order: passing takes first (lowest ASR error, then duration closest to the original), then failing takes by error.
``candidate_entry`` builds the ``candidates.json`` entry the dashboard reads (labels A-H, ``installed`` = best take).
"""
from __future__ import annotations

import math


def rank_line(line_id: str, scored: dict[str, dict], original_s: float) -> list[dict]:
    rows = []
    for take_id, v in scored.items():
        lid, label = take_id.split("~", 1)
        if lid != line_id:
            continue
        passes = v["verdict"] == "ok"
        dur = float(v.get("duration_s") or 0.0)
        fit = abs(math.log(dur / original_s)) if dur > 0 and original_s > 0 else 9.0
        rows.append({"label": label, "passes": passes, "wer": float(v["wer"]), "fit": fit})
    rows.sort(key=lambda r: (not r["passes"], round(r["wer"], 3), r["fit"], r["label"]))
    for i, r in enumerate(rows, start=1):
        r["rank"] = i
    return rows


def candidate_entry(line_id: str, speaker: str, scored: dict[str, dict], original_s: float, wavs: dict[str, str], texts: dict[str, str]) -> dict:
    ranked = rank_line(line_id, scored, original_s)
    by_label = {r["label"]: r for r in ranked}
    takes = []
    for label in sorted(by_label, key=lambda lab: (lab not in "KLMNO", lab)):          # the five original takes come first on the dashboard
        v = scored[f"{line_id}~{label}"]
        takes.append({"label": label, "file": f"{label}.wav", "hyp": v.get("hyp", ""), "wer": v["wer"], "wav": wavs.get(label, ""),
                      "text": texts.get(label, ""), "rank": by_label[label]["rank"], "passes": by_label[label]["passes"]})
    return {"speaker": speaker, "installed": ranked[0]["label"] if ranked else "", "unsolved": not any(r["passes"] for r in ranked), "takes": takes}
