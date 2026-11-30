"""Tests for run.asr_prescan.duplicated (no GPU)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from run import asr_prescan as ap  # noqa: E402


def test_duplicated():
    line = "Figyelem, maguk nyomorultak, Redmond Mann beszél!"
    assert ap.duplicated(line, "figyelem maguk nyomorultak redmond mann beszél figyelem maguk nyomorultak redmond mann beszél")
    assert not ap.duplicated(line, "figyelem maguk nyomorultak redmond mann beszél")
    assert not ap.duplicated("Igen!", "igen igen igen")          # too short to judge
