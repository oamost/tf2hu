import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run.rvc_step import auto_epochs  # noqa: E402


def test_big_corpus_needs_few_epochs():
    assert auto_epochs(1435, 8, 15000) == 84  # 180 steps/epoch


def test_small_corpus_is_capped():
    assert auto_epochs(90, 8, 15000) == 500


def test_floor_for_huge_corpus():
    assert auto_epochs(100000, 8, 15000) == 40


def test_rejects_nonpositive():
    with pytest.raises(ValueError):
        auto_epochs(0, 8, 15000)
