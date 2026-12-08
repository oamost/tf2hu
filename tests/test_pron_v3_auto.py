"""Automatic word verdicts from measured evidence (no model): own measurement first, then the mean P of the measured neighbours."""
import csv

from run import pron_v3_auto as A


def _row(word, p="-", neighbours="a P=0.90 ; b P=0.90", lines="3"):
    return {"id": "00001", "word": word, "lines": lines, "takes": "5", "p_measured": p, "neighbours": neighbours}


def test_own_measurement_rules_first():
    assert A.verdict(_row("x", p="0.92"))[0] == "OK"
    assert A.verdict(_row("x", p="0.60"))[0] == "RISK"
    assert A.verdict(_row("x", p="0.20"))[0] == "SWAP"


def test_neighbour_tiers():
    assert A.verdict(_row("x", neighbours="a P=0.90 ; b P=0.85"))[0] == "OK"
    assert A.verdict(_row("x", neighbours="a P=0.75 ; b P=0.70"))[0] == "RISK"
    assert A.verdict(_row("x", neighbours="a P=0.30 ; b P=0.40 heard 'y'"))[0] == "SWAP"
    assert A.verdict(_row("x", neighbours=""))[0] == "RISK"                 # no evidence at all: stay careful, never silently OK


def test_run_writes_only_missing_chunks_atomically(tmp_path):
    inn, out = tmp_path / "in", tmp_path / "out"
    inn.mkdir(); out.mkdir()
    for n in (0, 1):
        with (inn / f"chunk_{n:03d}.tsv").open("w", encoding="utf-8", newline="") as fh:
            w = csv.writer(fh, delimiter="\t", lineterminator="\n")
            w.writerow(["id", "word", "lines", "takes", "p_measured", "neighbours"])
            w.writerow([f"{n}0", "doki", "3", "5", "-", "a P=0.9 ; b P=0.9"])
    (out / "chunk_000.tsv").write_text("keep\n", encoding="utf-8")
    done = A.run(inn, out)
    assert done == ["chunk_001.tsv"] and (out / "chunk_000.tsv").read_text(encoding="utf-8") == "keep\n"
    rows = list(csv.DictReader((out / "chunk_001.tsv").open(encoding="utf-8"), delimiter="\t"))
    assert rows[0]["verdict"] == "OK" and rows[0]["reason"] == "NEIGH" and not list(out.glob("*.tmp"))
