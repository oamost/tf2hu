"""run.repair_u_select: which accepted clips need a new text (duplicates beyond the first, non-owned word tics over their cap) (hermetic)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from run import repair_u_select as us  # noqa: E402


def r(i, speaker, text):
    return {"id": i, "speaker": speaker, "label": "A", "text": text}


def test_the_first_clip_of_a_duplicate_group_keeps_its_text():
    rows = [r("S-3", "scout", "[happy] Igen!"), r("S-1", "scout", "Igen."), r("S-2", "scout", "igen"), r("E-1", "engineer", "Igen!")]
    chosen = us.select(rows)
    assert sorted(chosen) == ["S-2", "S-3"] and chosen["S-2"]["reasons"] == ["dup"]          # S-1 keeps it; another speaker's "Igen" is no duplicate


def test_owned_tics_are_kept_and_foreign_tics_are_selected():
    rows = [r("SN-1", "sniper", "Te tökfej!"), r("SC-1", "scout", "Te tökfej!"), r("SO-1", "soldier", "Átkozott kém!"), r("SC-2", "scout", "Átkozott kém!")]
    chosen = us.select(rows)
    assert "SN-1" not in chosen and "SO-1" not in chosen
    assert chosen["SC-1"]["reasons"] == ["tic:tökfej"] and chosen["SC-2"]["reasons"] == ["tic:átkoz"]


def test_capped_words_let_the_first_lines_through():
    fruit = "alma körte szilva barack meggy cseresznye eper málna dinnye narancs citrom mogyoró dió mandula szőlő".split()
    rows = [r(f"X-{n:02d}", "spy" if n % 2 else "medic", f"Hülye {fruit[n]}.") for n in range(15)]
    chosen = us.select(rows)
    assert sorted(chosen) == ["X-12", "X-13", "X-14"]                                    # cap 12 for "hülye" across the cast


def test_role_names_and_address_terms_are_not_tics():
    assert us.tic_keys("Szép munka, doktor, fiúk!") == set() and us.tic_keys("Pokolba is!") == {"pokolba"}
