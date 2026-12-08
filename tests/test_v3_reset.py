"""Pipeline v3 clean-slate reset: deletes only the listed old generated audio/state, keeps models, inputs and the dataset."""
from run import v3_actions


def _tree(tmp_path):
    data, state = tmp_path / "data", tmp_path / "data" / "state"
    for d in ("tts/heavy", "converted/heavy", "final/heavy", "mastered/heavy", "out/preview/src_v8/heavy", "review_candidates/0",
              "fix_work", "rvc/models", "rvc/dataset/heavy", "input/sound", "state/tts_verify", "state/review"):
        (data / d).mkdir(parents=True, exist_ok=True)
        (data / d / "f.bin").write_bytes(b"x")
    (state / "review" / "review.db").write_bytes(b"db")
    (state / "review" / "candidates.json").write_text("{}")
    (state / "lines.tsv").write_text("x")
    return data, state


def test_reset_removes_old_audio_and_keeps_models_inputs_and_tables(tmp_path):
    data, state = _tree(tmp_path)
    info = v3_actions.reset_old_audio(data, state, tmp_path / "backup")
    for gone in ("tts", "converted", "final", "mastered", "out/preview", "review_candidates", "fix_work"):
        assert not (data / gone).exists() or not any((data / gone).iterdir()), gone
    for kept in ("rvc/models/f.bin", "rvc/dataset/heavy/f.bin", "input/sound/f.bin"):
        assert (data / kept).is_file(), kept
    assert (state / "lines.tsv").is_file()
    assert (tmp_path / "backup" / "review.db").read_bytes() == b"db" and not (state / "review" / "review.db").exists()
    assert not (state / "review" / "candidates.json").exists() and info["removed_files"] >= 7
    assert (tmp_path / "backup" / "candidates.json").is_file() and (tmp_path / "backup" / "tts_verify" / "f.bin").is_file()   # kept as backup


def test_dry_run_changes_nothing(tmp_path):
    data, state = _tree(tmp_path)
    info = v3_actions.reset_old_audio(data, state, tmp_path / "backup", dry_run=True)
    assert (data / "tts" / "heavy" / "f.bin").is_file() and (state / "review" / "review.db").is_file() and info["removed_files"] >= 7


def test_refuses_a_target_outside_the_data_root(tmp_path):
    data, state = _tree(tmp_path)
    import pytest
    with pytest.raises(ValueError):
        v3_actions.reset_old_audio(data, tmp_path / "elsewhere", tmp_path / "backup")


def test_text_ready_needs_both_markers_and_finishes_the_word_merge(tmp_path):
    mk = tmp_path / "v3"
    calls = []
    def progress():
        return (3, 3)
    def merge():
        calls.append("merge"); return 10
    assert not v3_actions.text_ready(mk, progress, merge)             # variants marker missing, words merged now
    assert (mk / "text_words.done").is_file() and calls == ["merge"]
    (mk / "text_variants.done").write_text("x")
    assert v3_actions.text_ready(mk, progress, merge) and calls == ["merge"]   # words marker already there: no second merge


def test_text_ready_does_not_merge_while_chunks_are_missing(tmp_path):
    mk = tmp_path / "v3"
    assert not v3_actions.text_ready(mk, lambda: (2, 81), lambda: 1 / 0)
    assert not (mk / "text_words.done").exists()
