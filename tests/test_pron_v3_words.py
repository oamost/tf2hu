"""Pipeline v3 word verdict merge: completeness is checked before the text phase may be marked done."""
import csv

import pytest

from run import pron_v3_words as W

IN_H = ["id", "word", "lines", "takes", "p_measured", "neighbours"]
OUT_H = ["id", "word", "predicted_sound", "verdict", "reason", "swaps", "note"]


def _write(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t", lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def _tree(tmp_path, out_rows=None, chunks=(0,)):
    inn, out = tmp_path / "in", tmp_path / "out"
    for c in chunks:
        _write(inn / f"chunk_{c:03d}.tsv", IN_H, [[f"{c}0", "doki", "5", "9", "-", ""], [f"{c}1", "szanitéc", "2", "30", "0.01", ""]])
        rows = out_rows if out_rows is not None else [[f"{c}0", "doki", "doki", "OK", "NONE", "", ""],
                                                      [f"{c}1", "szanitéc", "szaniték", "SWAP", "MEASURED", "doki||orvos", ""]]
        if rows != "skip":
            _write(out / f"chunk_{c:03d}.tsv", OUT_H, rows)
    return inn, out


def test_merge_writes_words_table_and_verdict_lookup(tmp_path):
    inn, out = _tree(tmp_path)
    n = W.merge(inn, out, tmp_path / "words.tsv")
    assert n == 2
    v = W.verdicts(tmp_path / "words.tsv")
    assert v["szanitéc"] == ("SWAP", ["doki", "orvos"]) and v["doki"] == ("OK", [])


def test_missing_chunk_output_raises(tmp_path):
    inn, out = _tree(tmp_path, chunks=(0, 1))
    (out / "chunk_001.tsv").unlink()
    with pytest.raises(W.Incomplete):
        W.merge(inn, out, tmp_path / "words.tsv")


def test_row_without_verdict_raises(tmp_path):
    inn, out = _tree(tmp_path, out_rows=[["00", "doki", "", "", "", "", ""], ["01", "szanitéc", "", "SWAP", "M", "", ""]])
    with pytest.raises(W.Incomplete):
        W.merge(inn, out, tmp_path / "words.tsv")


def test_word_missing_from_output_raises(tmp_path):
    inn, out = _tree(tmp_path, out_rows=[["00", "doki", "d", "OK", "NONE", "", ""]])
    with pytest.raises(W.Incomplete):
        W.merge(inn, out, tmp_path / "words.tsv")


def test_ready_reports_progress(tmp_path):
    inn, out = _tree(tmp_path, chunks=(0, 1))
    (out / "chunk_001.tsv").unlink()
    done, total = W.progress(inn, out)
    assert (done, total) == (1, 2)
