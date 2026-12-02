"""Glossary built from the game's own localization files (tf_english.txt / tf_hungarian.txt)."""
from run import tf2_glossary as g

EN = '''"lang"
{
 "Tokens"
 {
  "TF_Class_Name_Medic"   "Medic"
  "TF_Class_Name_HWGuy"   "Heavy"
  "TF_Object_Sentry"      "Sentry Gun"
  "TF_Weapon_Medigun"     "Medi Gun"
  "TF_Map_Something"      "Some Map"
  "TF_Weapon_Long"        "This is a very long description of a weapon that must not become a glossary term"
 }
}'''
HU = '''"lang"
{
 "Tokens"
 {
  "TF_Class_Name_Medic"   "Szanitéc"
  "TF_Class_Name_HWGuy"   "Gépágyús"
  "TF_Object_Sentry"      "Őrtorony"
  "TF_Weapon_Medigun"     "gyógypuska"
  "TF_Map_Something"      "Valami pálya"
  "TF_Weapon_Long"        "Hosszú leírás"
 }
}'''


def test_parse_reads_quoted_pairs_lowercased():
    d = g.parse(EN)
    assert d["tf_class_name_medic"] == "Medic"
    assert d["tf_object_sentry"] == "Sentry Gun"


def test_build_keeps_only_wanted_prefixes_and_short_terms():
    rows = g.build(g.parse(EN), g.parse(HU), {})
    by_en = {r["english"]: r for r in rows}
    assert by_en["Medic"]["hungarian"] == "Szanitéc"
    assert by_en["Sentry Gun"]["hungarian"] == "Őrtorony"
    assert "Some Map" not in by_en                      # tf_map_* is not a prefix we want
    assert not any(len(r["english"]) > 40 for r in rows)


def test_d3_safe_is_no_when_any_word_is_risky():
    rows = g.build(g.parse(EN), g.parse(HU), {"szanitéc": 0.01, "őrtorony": 0.9})
    by_en = {r["english"]: r for r in rows}
    assert by_en["Medic"]["d3_safe"] == "no"
    assert "szanitéc" in by_en["Medic"]["note"]
    assert by_en["Sentry Gun"]["d3_safe"] == "yes"


def test_duplicates_are_collapsed():
    en = EN.replace('"TF_Map_Something"      "Some Map"', '"TF_Object_Sentry2"     "Sentry Gun"')
    hu = HU.replace('"TF_Map_Something"      "Valami pálya"', '"TF_Object_Sentry2"     "Őrtorony"')
    rows = g.build(g.parse(en), g.parse(hu), {})
    assert [r["english"] for r in rows].count("Sentry Gun") == 1
