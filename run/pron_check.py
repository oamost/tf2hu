"""Second opinion on every failed clip: pronunciation error, or something else? (owner policy)

    thirdparty/rvc_env/bin/python -m run.pron_check --all [--batch-size 16]

For each speaker, the clips whose NEWEST Whisper-gate verdict is ``bad`` are transcribed again with the
Hungarian fine-tuned Whisper (``thirdparty/whisper-large-v3-hu``, Apache-2.0).  Then:

* the Hungarian ASR accepts the clip (same length-aware gate)         -> ``noise_ok``: accepted as is;
* both ASRs fail it and ``pipeline.pron_class`` sees a distorted word  -> ``pronunciation`` -> F5;
* anything else (loop, empty, swallowed/extra words, ASR disagreement)  -> ``retake_other`` -> Drama 3 retakes.

Clips listed in ``state/gap_compact/<speaker>.tsv`` (silence was cut) are NEVER sent to F5: a
``pronunciation`` verdict on them is turned into ``retake_other`` (reason ``gap_clip``).

Output per speaker: ``state/pron_check/<speaker>.tsv`` (id class reason wer_generic wer_hu hyp_generic hyp_hu),
``<speaker>.f5.txt`` and ``<speaker>.retake.txt`` (one id per line).  The generic gate's table is not modified.
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

from common import paths
from pipeline import pron_class
from pipeline.gap_compact import read_sidecar
from run import tts_batch as batch
from run import tts_verify as verify

HU_MODEL_DIR = paths.THIRDPARTY / "whisper-large-v3-hu"
HEADER = ("id", "class", "reason", "wer_generic", "wer_hu", "ref_text", "hyp_generic", "hyp_hu")


def newest_bad(speaker: str) -> list[dict]:
    table = paths.STATE / "tts_verify" / f"{speaker}.tsv"
    if not table.is_file():
        return []
    newest: dict[str, dict] = {}
    for row in verify.read_table(table):
        newest[row["id"]] = row
    return [row for row in newest.values() if row.get("verdict") == "bad"]


def newest_rows(speaker: str, verdict: str) -> list[dict]:
    table = paths.STATE / "tts_verify" / f"{speaker}.tsv"
    if not table.is_file():
        return []
    newest: dict[str, dict] = {}
    for row in verify.read_table(table):
        newest[row["id"]] = row
    return [row for row in newest.values() if row.get("verdict") == verdict]


def scan_speaker(speaker: str, transcribe, out_root: Path | None = None) -> dict:
    """Hidden pronunciation errors in clips that PASSED the gate (two-ASR consensus on a distorted word)."""
    out = Path(out_root) if out_root is not None else paths.STATE / "pron_check"
    out.mkdir(parents=True, exist_ok=True)
    gap_ids = set(read_sidecar(speaker))
    candidates = []
    for row in newest_rows(speaker, "ok"):
        if row["id"] in gap_ids or not Path(row["path"]).is_file():
            continue
        ref = verify.normalise(row["ref_text"])
        if verify.normalise(row["hyp_text"]) == ref:   # heard exactly as written: no distortion to confirm
            continue
        candidates.append((row, ref))
    hypotheses = transcribe([row["path"] for row, _ in candidates]) if candidates else []
    results = []
    for (row, ref), hyp_hu in zip(candidates, hypotheses):
        klass, reason = pron_class.consensus_pronunciation(ref, verify.normalise(row["hyp_text"]),
                                                           verify.normalise(hyp_hu))
        results.append((row["id"], klass, reason, row["wer"], ref, row["hyp_text"], hyp_hu))
    with (out / f"{speaker}.scan.tsv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(("id", "class", "reason", "wer_generic", "ref_text", "hyp_generic", "hyp_hu"))
        writer.writerows(results)
    ids = [r[0] for r in results if r[1] == "pronunciation"]
    (out / f"{speaker}.f5scan.txt").write_text("".join(i + "\n" for i in ids), encoding="utf-8")
    return {"speaker": speaker, "ok_clips": len(newest_rows(speaker, "ok")), "heard_off": len(candidates),
            "pronunciation": len(ids)}


def decide(row: dict, hyp_hu: str, gap_ids: set[str]) -> tuple[str, str, float]:
    """(class, reason, hu error) for one failed clip; pure given the transcript."""
    result = verify.evaluate(row["ref_text"], hyp_hu)
    if result["verdict"] == "ok":
        return "noise_ok", "hu_asr_accepts", result["wer"]
    klass, reason = pron_class.classify_failure(
        verify.normalise(row["ref_text"]), verify.normalise(row["hyp_text"]),
        verify.normalise(hyp_hu))
    if klass == "pronunciation" and row["id"] in gap_ids:
        return "retake_other", "gap_clip", result["wer"]
    return klass, reason, result["wer"]


def run_speaker(speaker: str, transcribe, out_root: Path | None = None) -> dict:
    out = Path(out_root) if out_root is not None else paths.STATE / "pron_check"
    out.mkdir(parents=True, exist_ok=True)
    rows = [r for r in newest_bad(speaker) if Path(r["path"]).is_file()]
    gap_ids = set(read_sidecar(speaker))
    hypotheses = transcribe([r["path"] for r in rows]) if rows else []
    results = []
    for row, hyp_hu in zip(rows, hypotheses):
        klass, reason, wer_hu = decide(row, hyp_hu, gap_ids)
        results.append((row["id"], klass, reason, row["wer"], f"{wer_hu:.4f}",
                        row["ref_text"], row["hyp_text"], hyp_hu))
    tmp = out / f"{speaker}.tsv"
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, delimiter="\t", lineterminator="\n")
        writer.writerow(HEADER)
        writer.writerows(results)
    f5 = [r[0] for r in results if r[1] == "pronunciation"]
    retake = [r[0] for r in results if r[1] == "retake_other"]
    (out / f"{speaker}.f5.txt").write_text("".join(i + "\n" for i in f5), encoding="utf-8")
    (out / f"{speaker}.retake.txt").write_text("".join(i + "\n" for i in retake), encoding="utf-8")
    return {"speaker": speaker, "bad": len(rows), "noise_ok": sum(r[1] == "noise_ok" for r in results),
            "pronunciation": len(f5), "retake": len(retake)}


def main(argv=None, *, transcribe=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--speaker")
    group.add_argument("--all", action="store_true")
    group.add_argument("--speakers", nargs="+", metavar="S", help="several speakers (parallel shards)")
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--scan-ok", action="store_true",
                        help="scan the clips that PASSED the gate for hidden distorted words (writes <speaker>.scan.tsv, <speaker>.f5scan.txt)")
    parser.add_argument("--skip-existing", action="store_true",
                        help="skip speakers whose pron_check table already exists (parallel shards / resume)")
    args = parser.parse_args(argv)
    if args.all:
        speakers = sorted(p.stem for p in (paths.STATE / "tts_verify").glob("*.tsv"))
    elif args.speakers:
        speakers = list(args.speakers)
    else:
        speakers = [args.speaker]
    suffix = ".scan.tsv" if args.scan_ok else ".tsv"
    if args.skip_existing:
        speakers = [s for s in speakers if not (paths.STATE / "pron_check" / f"{s}{suffix}").is_file()]
    if transcribe is None:
        transcribe = verify.whisper_transcriber(HU_MODEL_DIR, batch_size=args.batch_size)
    if args.scan_ok:
        print(f"{'speaker':<14}{'ok clips':>9}{'heard off':>10}{'pronunc':>9}")
        total = [0, 0, 0]
        for speaker in speakers:
            report = scan_speaker(speaker, transcribe)
            total = [total[0] + report["ok_clips"], total[1] + report["heard_off"], total[2] + report["pronunciation"]]
            print(f"{speaker:<14}{report['ok_clips']:>9}{report['heard_off']:>10}{report['pronunciation']:>9}", flush=True)
        print(f"{'TOTAL':<14}{total[0]:>9}{total[1]:>10}{total[2]:>9}")
        return 0
    totals = {"bad": 0, "noise_ok": 0, "pronunciation": 0, "retake": 0}
    print(f"{'speaker':<14}{'bad':>6}{'noise_ok':>9}{'pronunc':>9}{'retake':>8}")
    for speaker in speakers:
        report = run_speaker(speaker, transcribe)
        for key in totals:
            totals[key] += report[key]
        print(f"{speaker:<14}{report['bad']:>6}{report['noise_ok']:>9}{report['pronunciation']:>9}{report['retake']:>8}", flush=True)
    print(f"{'TOTAL':<14}{totals['bad']:>6}{totals['noise_ok']:>9}{totals['pronunciation']:>9}{totals['retake']:>8}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
