"""Pipeline v3 entry: pilot selection and pilot metrics (pure parts)."""
import json

from run import v3_main


def test_main_module_imports_and_exposes_the_cli():
    assert callable(v3_main.main) and callable(v3_main.build_actions)


def test_reference_english_prefers_the_official_text(tmp_path):
    f = tmp_path / "en.tsv"
    f.write_text("path\tenglish\nsound/a.mp3\tMedic, over here!\nsound/b.mp3\t[Textless]\nsound/d.mp3\tGo!\n", encoding="utf-8")
    got = v3_main.reference_english({"sound/a.mp3": "medic over here", "sound/b.mp3": "argh", "sound/c.mp3": "spy", "sound/d.mp3": "go go"}, f)
    assert got == {"sound/a.mp3": "Medic, over here!", "sound/b.mp3": "argh", "sound/c.mp3": "spy", "sound/d.mp3": "go go"}
