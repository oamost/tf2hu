from __future__ import annotations

import csv
import hashlib
import io
import math
import re
import struct
import tempfile
import unittest
import wave
import zlib
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from srctools import Keyvalues

from mapping.variant_profiles import (
    SPEAKER_NORMAL_F0_HZ,
    VARIANT_SPECS,
    apply_variant_dsp,
    build_mvm_ffmpeg_filter,
    census_variants,
    classify_line_variant,
    compute_mvm_pitch_ratio,
    estimate_voiced_f0_hz,
    resolve_line_dsp_variant,
)
from mapping.path_map import ROOT, build_path_map, by_line_id


class VariantOwnershipCardsTests(unittest.TestCase):
    """Audit cards are evidence pointers, never a new production routing policy.

    ``source_family`` removes only the trailing take number from the source
    path.  This is an organizational key, NOT evidence of who performed it.
    Source-wave locators use ``input/path#exact soundscript event``; a direct
    wave reference establishes event membership, not performer ownership.
    """

    @classmethod
    def setUpClass(cls) -> None:
        cls.catalogue = build_path_map()
        # Recalculate independently of the cards and their dispositions.  All
        # non-robot-tree MvM marker paths belong, including preserved exceptions
        # and drops if the underlying catalogue ever gains any.
        cls.targets = {
            entry.line_id: entry for entry in cls.catalogue
            if "_mvm_" in entry.rel_path.casefold()
            and "mvm" not in Path(entry.rel_path.casefold()).parts[:-1]
        }
        cls.exceptions = {
            *(f"ADMIN-{number:04d}" for number in range(197, 212)),
            *(f"ENGIN-{number:04d}" for number in range(344, 347)),
            *(f"HEAVY-{number:04d}" for number in range(361, 365)),
            *(f"MEDIC-{number:04d}" for number in range(189, 192)),
            *(f"SOLDI-{number:04d}" for number in range(961, 965)),
        }

    def _cards(self) -> list[dict[str, str]]:
        path = ROOT / "mapping/variant_ownership.tsv"
        self.assertTrue(path.is_file(), "exact-path ownership audit cards are missing")
        with path.open(encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            self.assertEqual(reader.fieldnames, [
                "group_id", "source_family", "id", "path", "source_bytes",
                "source_crc32", "catalogue_speaker", "verdict", "current_variant",
                "disposition", "performer", "source_wave_evidence", "ownership_evidence",
            ])
            rows = list(reader)
        self.assertTrue(all(set(row) == set(reader.fieldnames) and all(row.values())
                            for row in rows), "malformed/empty audit fields")
        return rows

    def test_cards_cover_every_exact_target_once_and_recount_drops(self) -> None:
        rows = self._cards()
        self.assertEqual(Counter(row["id"] for row in rows),
                         Counter({line_id: 1 for line_id in self.targets}))
        self.assertEqual(Counter(row["path"] for row in rows),
                         Counter({entry.sound_rel_path: 1 for entry in self.targets.values()}))
        self.assertEqual(len(self.catalogue), 12728)
        self.assertEqual(Counter(entry.verdict for entry in self.catalogue),
                         {"translate": 11933, "drop": 795})
        self.assertEqual(len(self.targets), 429)
        self.assertEqual(Counter(entry.verdict for entry in self.targets.values()),
                         {"translate": 429})
        self.assertEqual(Counter(row["disposition"] for row in rows),
                         {"unresolved_source_owner_review": 301,
                           "preserved_verified_ordinary": 29,
                           "source_verified_owner_pending_adoption": 99})

    def test_groups_are_stable_source_families_of_at_most_ten_exact_paths(self) -> None:
        rows = self._cards()
        families = defaultdict(list)
        for entry in self.targets.values():
            # No speaker/subject inference: strip a take suffix only.
            family = re.sub(r"\d+$", "", Path(entry.rel_path).stem).rstrip("_")
            families[family].append(entry)
        expected = []
        for family, entries in sorted(families.items()):
            for index, entry in enumerate(sorted(entries, key=lambda item: item.sound_rel_path)):
                group = f"T6.59.{family}.{index // 10 + 1:02d}"
                expected.append((group, family, entry.line_id, entry.sound_rel_path))
        self.assertEqual([(row["group_id"], row["source_family"], row["id"], row["path"])
                          for row in rows], expected)
        groups = Counter(row["group_id"] for row in rows)
        self.assertTrue(all(1 <= count <= 10 for count in groups.values()))
        # An eleven-take source family must be split, not silently truncated.
        self.assertEqual(groups["T6.59.demoman_mvm_resurrect.01"], 10)
        self.assertEqual(groups["T6.59.demoman_mvm_resurrect.02"], 1)

    def test_cards_bind_pristine_audio_identity_and_leave_routing_unchanged(self) -> None:
        rows = self._cards()
        for row in rows:
            entry = self.targets[row["id"]]
            with self.subTest(line_id=entry.line_id):
                self.assertEqual(row["path"], entry.sound_rel_path)
                self.assertEqual(row["source_bytes"], str(entry.source_bytes))
                self.assertEqual(row["source_crc32"], entry.source_crc32)
                raw = entry.input_path.read_bytes()
                self.assertEqual(len(raw), entry.source_bytes)
                self.assertEqual(f"{zlib.crc32(raw):08x}", entry.source_crc32)
                self.assertEqual(row["catalogue_speaker"], entry.speaker)
                self.assertEqual(row["verdict"], entry.verdict)
                variant = classify_line_variant(entry.rel_path, speaker=entry.speaker)
                self.assertEqual(row["current_variant"], variant)
                if entry.line_id in self.exceptions:
                    self.assertEqual((row["disposition"], row["performer"], variant),
                                     ("preserved_verified_ordinary", entry.speaker, "base"))
                    self.assertNotEqual(row["ownership_evidence"], "unknown")
                elif entry.line_id in {"DEMOM-0243", "DEMOM-0244", "DEMOM-0245", "DEMOM-0246",
                                       "DEMOM-0247", "DEMOM-0248", "DEMOM-0249",
                                       "DEMOM-0250", "DEMOM-0251", "DEMOM-0252",
                                       "DEMOM-0253", "DEMOM-0254",
                                       "DEMOM-0255", "DEMOM-0256", "DEMOM-0257",
                                       "DEMOM-0258", "DEMOM-0259", "DEMOM-0260",
                                       "DEMOM-0261", "DEMOM-0262", "DEMOM-0263",
                                       "DEMOM-0264", "DEMOM-0265",
                                       "ENGIN-0319", "ENGIN-0320",
                                       "ENGIN-0321", "ENGIN-0322",
                                       "ENGIN-0323", "ENGIN-0324",
                                       "ENGIN-0325",
                                       "ENGIN-0326", "ENGIN-0327",
                                       "ENGIN-0328", "ENGIN-0329",
                                       "ENGIN-0330", "ENGIN-0331",
                                       "ENGIN-0332", "ENGIN-0333",
                                       "ENGIN-0334", "ENGIN-0335",
                                       "ENGIN-0336",
                                       "ENGIN-0337",
                                       "ENGIN-0338", "ENGIN-0339",
                                       "ENGIN-0340",
                                       "ENGIN-0341",
                                       "ENGIN-0342",
                                       "ENGIN-0343",
                                       "ENGIN-0347", "ENGIN-0348",
                                        "ENGIN-0349", "ENGIN-0350",
                                        "ENGIN-0351",
                                        "ENGIN-0352", "ENGIN-0353",
                                        "ENGIN-0354", "ENGIN-0355",
                                        "ENGIN-0356", "ENGIN-0357",
                                        "ENGIN-0358",
                                        "ENGIN-0359",
                                        "ENGIN-0360", "ENGIN-0361",
                                        "ENGIN-0362",
                                        "ENGIN-0363", "ENGIN-0364",
                                        "ENGIN-0365", "ENGIN-0366",
                                        "ENGIN-0367", "ENGIN-0368",
                                        "ENGIN-0369",
                                        "ENGIN-0370",
                                        "ENGIN-0371",
                                        "ENGIN-0372",
                                        "ENGIN-0373",
                                        "ENGIN-0374",
                                        "ENGIN-0375", "ENGIN-0376",
                                        "ENGIN-0377", "ENGIN-0378",
                                        "ENGIN-0379", "ENGIN-0380",
                                        "ENGIN-0381", "ENGIN-0382",
                                        "ENGIN-0383",
                                        "ENGIN-0384",
                                        "HEAVY-0333", "HEAVY-0334",
                                        "HEAVY-0335",
                                        "HEAVY-0336", "HEAVY-0337",
                                        "HEAVY-0338", "HEAVY-0339",
                                        "HEAVY-0340", "HEAVY-0341",
                                        "HEAVY-0342", "HEAVY-0343",
                                        "HEAVY-0344", "HEAVY-0345"}:
                    performer = {"ENGIN": "engineer", "DEMOM": "demoman",
                                 "HEAVY": "heavy"}[entry.line_id.split("-")[0]]
                    self.assertEqual((row["disposition"], row["performer"], variant),
                                     ("source_verified_owner_pending_adoption", performer, "mvm_normal"))
                    self.assertNotEqual(row["ownership_evidence"], "unknown")
                else:
                    self.assertEqual((row["disposition"], row["performer"],
                                      row["ownership_evidence"], variant),
                                     ("unresolved_source_owner_review", "unknown", "unknown",
                                      "mvm_normal"))
        self.assertEqual({row["id"] for row in rows
                          if row["disposition"] == "preserved_verified_ordinary"},
                         self.exceptions)
        counts = Counter(classify_line_variant(entry.rel_path, speaker=entry.speaker)
                         for entry in self.catalogue if entry.verdict == "translate")
        self.assertEqual(counts, {"base": 6897, "mvm_normal": 2816,
                                  "mvm_giant": 1294, "compmode": 926})

    def test_wave_evidence_resolves_exact_events_and_missing_evidence_stays_unknown(self) -> None:
        rows = self._cards()
        evidence = defaultdict(set)
        used_sources = set()
        for source in sorted((ROOT / "input/scripts").glob("game_sounds*.txt")):
            # The phoneme file is binary/phonetic transcript data, not an event
            # soundscript.  Do not decode it as KeyValues or invent wave links.
            if source.name == "game_sounds_vo_phonemes.txt":
                continue
            tree = Keyvalues.parse(source.read_text(encoding="utf-8"), filename=str(source))
            for event in tree:
                if not event.has_children():
                    continue
                for leaf in event.iter_tree():
                    if leaf.name == "wave":
                        path = "sound/" + leaf.value.replace("\\", "/").casefold()
                        evidence[path].add(f"{source.relative_to(ROOT).as_posix()}#{event.real_name}")
        missing = set()
        for row in rows:
            want = evidence[row["path"].casefold()]
            if want:
                self.assertEqual(row["source_wave_evidence"].split(";"), sorted(want), row["id"])
                used_sources.update(ref.split("#")[0] for ref in want)
            else:
                self.assertEqual(row["source_wave_evidence"], "unknown", row["id"])
                missing.add(row["id"])
        self.assertEqual(missing, {
            *(f"ADMIN-{number:04d}" for number in range(212, 218)),
            *(f"HEAVY-{number:04d}" for number in range(379, 383)),
        })
        # Asserted source locators must still resolve to pristine manifest bytes.
        with (ROOT / "mapping/manifest_text.tsv").open(encoding="utf-8", newline="") as handle:
            manifest = {"input/" + row["path"]: row for row in csv.DictReader(handle, delimiter="\t")}
        for source in used_sources:
            raw = (ROOT / source).read_bytes()
            self.assertEqual(len(raw), int(manifest[source]["bytes"]), source)
            self.assertEqual(f"{zlib.crc32(raw):08x}", manifest[source]["crc32"], source)

    def test_preserved_ownership_evidence_uses_existing_announcer_and_defender_rules(self) -> None:
        rows = self._cards()
        with (ROOT / "mapping/manifest_text.tsv").open(encoding="utf-8", newline="") as handle:
            manifest = {"input/" + row["path"]: row for row in csv.DictReader(handle, delimiter="\t")}
        for row in rows:
            if row["id"] not in self.exceptions:
                continue
            with self.subTest(line_id=row["id"]):
                source, anchor = row["ownership_evidence"].split("#")
                raw = (ROOT / source).read_bytes()
                self.assertEqual(len(raw), int(manifest[source]["bytes"]), source)
                self.assertEqual(f"{zlib.crc32(raw):08x}", manifest[source]["crc32"], source)
                if row["id"].startswith("ADMIN-"):
                    self.assertEqual(source, "input/scripts/game_sounds_vo_mvm.txt")
                    self.assertIn(row["ownership_evidence"], row["source_wave_evidence"].split(";"))
                    tree = Keyvalues.parse((ROOT / source).read_text(encoding="utf-8"))
                    event = tree.find_key(anchor)
                    self.assertTrue(event.real_name.startswith("Announcer.MVM_"))
                    self.assertEqual(event["channel"], "CHAN_VOICE2")
                else:
                    speaker = row["catalogue_speaker"]
                    self.assertEqual(source, f"input/scripts/talker/{speaker}.txt")
                    self.assertEqual(anchor, f"Rule MvMGiantCallout{speaker.title()}")
                    text = (ROOT / source).read_text(encoding="utf-8")
                    # Talker is a response-rules language, not KeyValues.  Read
                    # this exact simple rule only; don't implement a new parser.
                    rule = re.search(r"\b" + re.escape(anchor) + r"\s*\{([^}]+)\}", text)
                    self.assertIsNotNone(rule)
                    criteria = re.search(r"\bcriteria\s+([^\n]+)", rule.group(1)).group(1).split()
                    self.assertIn("ConceptMvMGiantCallout", criteria)
                    self.assertIn("IsMvMDefender", criteria)
                    self.assertIn(f"Is{speaker.title()}", criteria)

    def test_demoman_common_loot_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.demoman_mvm_loot_common.01"}
        expected = {"DEMOM-0243": (7791, "demoman_mvm_loot_common01"),
                    "DEMOM-0244": (7794, "demoman_mvm_loot_common02"),
                    "DEMOM-0245": (7792, "demoman_mvm_loot_common03"),
                    "DEMOM-0246": (7793, "demoman_mvm_loot_common04")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "demoman")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        talker = (ROOT / "input/scripts/talker/events.txt").read_text(encoding="utf-8")
        rule = re.search(r"\bRule DemomanMvMLootCommon\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse DemomanMvMLootCommon\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1), r"criteria\s+ConceptMvMLootCommon\s+IsDemoman\b")
        self.assertIn("Response DemomanMvMLootCommon", rule.group(1))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            scenes = parse_scenes_image(io.BytesIO(image.read()))
            image_crc = f"{image.crc:08x}"
        sounds = Keyvalues.parse((ROOT / "input/scripts/game_sounds_vo.txt").read_text(encoding="utf-8"))
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            scene_path = f"scenes/player/demoman/low/{number}.vcd"
            self.assertIn(f'"{scene_path}"', response.group(1))
            scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
            self.assertEqual(scenes[scene_crc].sounds, [event_name])
            event = sounds.find_key(event_name)
            self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
            self.assertEqual(event["channel"], "CHAN_VOICE")
            self.assertEqual(event["pitch"], "PITCH_NORM")
            self.assertIn("input/scripts/talker/events.txt#Rule DemomanMvMLootCommon", row["ownership_evidence"])
            self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32={image_crc}#{scene_path}",
                          row["ownership_evidence"])
            self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
            self.assertIn("#L15337-L15354", row["ownership_evidence"])

    def test_demoman_godlike_loot_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = [r for r in self._cards()
                    if r["group_id"] == "T6.59.demoman_mvm_loot_godlike.01"]
        self.assertEqual([r["id"] for r in selected], ["DEMOM-0247"])
        row = selected[0]
        self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                         ("source_verified_owner_pending_adoption", "demoman", "mvm_normal"))
        scene_path = "scenes/player/demoman/low/7797.vcd"
        event_name = "demoman_mvm_loot_godlike01"
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule DemomanMvMLootUltraRare\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse DemomanMvMLootUltraRare\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1), r"criteria\s+ConceptMvMLootUltraRare\s+IsDemoman\b")
        self.assertIn("Response DemomanMvMLootUltraRare", rule.group(1))
        self.assertIn(f'"{scene_path}"', response.group(1))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
        self.assertEqual(scene_crc, 0xb7406345)
        self.assertEqual(scenes[scene_crc].sounds, [event_name])
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        event = Keyvalues.parse(sound_bytes.decode("utf-8")).find_key(event_name)
        self.assertEqual(event["wave"], "vo/demoman_mvm_loot_godlike01.mp3")
        self.assertEqual(event["channel"], "CHAN_VOICE")
        self.assertEqual(event["pitch"], "PITCH_NORM")
        self.assertEqual(row["path"], "sound/" + event["wave"])
        wave_bytes = (ROOT / "input" / row["path"]).read_bytes()
        self.assertEqual(len(wave_bytes), 59666)
        self.assertEqual(f"{zlib.crc32(wave_bytes):08x}", "2c527d25")
        self.assertEqual(hashlib.sha256(wave_bytes).hexdigest(),
                         "bf1d54e73f043948498d302e1cc5817baf76470b6b8cfe9dd92e46cb13784bcd")
        self.assertEqual(row["source_wave_evidence"],
                         "input/scripts/game_sounds_vo.txt#demoman_mvm_loot_godlike01")
        self.assertIn("input/scripts/talker/events.txt#Rule DemomanMvMLootUltraRare",
                      row["ownership_evidence"])
        self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                      row["ownership_evidence"])

    def test_demoman_rare_loot_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.demoman_mvm_loot_rare.01"}
        expected = {"DEMOM-0248": (7795, "demoman_mvm_loot_rare01"),
                    "DEMOM-0249": (7796, "demoman_mvm_loot_rare02")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "demoman", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule DemomanMvMLootRare\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse DemomanMvMLootRare\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1), r"criteria\s+ConceptMvMLootRare\s+IsDemoman\b")
        self.assertIn("Response DemomanMvMLootRare", rule.group(1))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "DEMOM-0248": (33334, "7083e526",
                           "6ff0897e18385705ca28b88945d6467b3fa10f192068c6f280ce75ba97089d5a"),
            "DEMOM-0249": (53396, "b57607a3",
                           "0e35ba8bc7c69ab95a1d76c6b869c4bdae8bc6e59b1d357949395707154ca0c8"),
        }
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/demoman/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc,
                                 0xcd803025 if number == 7795 else 0x8a204af5)
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertIn("input/scripts/talker/events.txt#Rule DemomanMvMLootRare",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("#L15337-L15354", row["ownership_evidence"])
        self.assertEqual(selected["DEMOM-0248"]["source_wave_evidence"],
                         "input/scripts/game_sounds_taunt_workshop.txt#demo_taunt_commending_clap_A;"
                         "input/scripts/game_sounds_vo.txt#demoman_mvm_loot_rare01")
        self.assertEqual(selected["DEMOM-0249"]["source_wave_evidence"],
                         "input/scripts/game_sounds_taunt_workshop.txt#"
                         "demo_taunt_forehead_slice_demoman_specialcompleted09;"
                         "input/scripts/game_sounds_vo.txt#demoman_mvm_loot_rare02")

    def test_demoman_mannhattan_gate_atk_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.demoman_mvm_mannhattan_gate_atk.01"}
        expected = {"DEMOM-0250": (7798, "demoman_mvm_mannhattan_gate_atk01"),
                    "DEMOM-0251": (7800, "demoman_mvm_mannhattan_gate_atk02"),
                    "DEMOM-0252": (7799, "demoman_mvm_mannhattan_gate_atk03")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "demoman", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule DemomanMannhattanGateAttack\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse DemomanMannhattanGateAttack\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMannhattanGateAttack\s+"
                         r"NotMannhattanGateAttackCooldown\s+IsDemoman\b")
        self.assertIn("Response DemomanMannhattanGateAttack", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/player/demoman/low/7798.vcd",
                          "scenes/player/demoman/low/7799.vcd",
                          "scenes/player/demoman/low/7800.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "DEMOM-0250": (35424, "3abdc80b",
                           "622ace50abeb25401bb4385b31afa0bb4a3865f49f2422d59eddbe62457abdac"),
            "DEMOM-0251": (34170, "a5cc2856",
                           "ed3a82355627d2d37d1ad158e60b6a8ba635bd3c4434e91a0791bd6d7a3cb97a"),
            "DEMOM-0252": (44201, "1fe99a35",
                           "3b7b09544ba35c8cb1e20191ca521aa534ef9260f0841e6c3dbe9a8360a5ed12"),
        }
        scene_crcs = {7798: 0x3510f494, 7799: 0x0870dd24, 7800: 0xd4279e74}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/demoman/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc, scene_crcs[number])
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/events.txt#Rule DemomanMannhattanGateAttack",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])

    def test_demoman_mannhattan_gate_take_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.demoman_mvm_mannhattan_gate_take.01"}
        # The response scene order (7801, 7802) is crossed against the take
        # numbers: 7802.vcd plays take01, 7801.vcd plays take02.
        expected = {"DEMOM-0253": (7802, "demoman_mvm_mannhattan_gate_take01"),
                    "DEMOM-0254": (7801, "demoman_mvm_mannhattan_gate_take02")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "demoman", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule DemomanMannhattanGateTake\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse DemomanMannhattanGateTake\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1), r"criteria\s+ConceptMannhattanGateTake\s+IsDemoman\b")
        self.assertIn("Response DemomanMannhattanGateTake", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/player/demoman/low/7801.vcd",
                          "scenes/player/demoman/low/7802.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "DEMOM-0253": (45037, "15a53df8",
                           "c9b7f7d8476656c2a63656b00638157bd98d566eadcb68ed4d0a7c72beba6274"),
            "DEMOM-0254": (41694, "a4d003f8",
                           "edc818401ee7a710089677c6fe54889d2277e0d0e0d408577ee7b90c129181d6"),
        }
        scene_crcs = {7801: 0xe947b7c4, 7802: 0xaee7cd14}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/demoman/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc, scene_crcs[number])
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/events.txt#Rule DemomanMannhattanGateTake",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])

    def test_demoman_mvm_resurrect_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.demoman_mvm_resurrect.01"}
        # Scene numbers are crossed against the take numbers: 7697.vcd plays
        # take04, 7699.vcd take05, 7701.vcd take06, 7702.vcd take07, 7694.vcd
        # take08, 7695.vcd take09 and 7696.vcd take10.
        expected = {"DEMOM-0255": (7691, "demoman_mvm_resurrect01"),
                    "DEMOM-0256": (7692, "demoman_mvm_resurrect02"),
                    "DEMOM-0257": (7693, "demoman_mvm_resurrect03"),
                    "DEMOM-0258": (7697, "demoman_mvm_resurrect04"),
                    "DEMOM-0259": (7699, "demoman_mvm_resurrect05"),
                    "DEMOM-0260": (7701, "demoman_mvm_resurrect06"),
                    "DEMOM-0261": (7702, "demoman_mvm_resurrect07"),
                    "DEMOM-0262": (7694, "demoman_mvm_resurrect08"),
                    "DEMOM-0263": (7695, "demoman_mvm_resurrect09"),
                    "DEMOM-0264": (7696, "demoman_mvm_resurrect10")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "demoman", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule DemomanMvmResurrected\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse DemomanMvmResurrected\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1), r"criteria\s+ConceptMvMResurrected\s+IsDemoman\b")
        self.assertIn("Response DemomanMvmResurrected", rule.group(1))
        # The response is the complete scene set for this class callout; the
        # eleventh take (7698.vcd -> resurrect11) belongs to group .02.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         [f"scenes/player/demoman/low/{number}.vcd"
                          for number in (7691, 7692, 7693, 7694, 7695, 7696,
                                         7697, 7698, 7699, 7701, 7702)])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "DEMOM-0255": (24139, "f6b7be9e",
                           "ba4f3b977addc783629ffe0991f2b709c490fc6d25fa46452d2875fc59d83b4d"),
            "DEMOM-0256": (17870, "0b10c473",
                           "1791247947806208a981c7458bf82a73e523486427ca1cf9b9decbbad081f6a2"),
            "DEMOM-0257": (42529, "37a047b5",
                           "e8a8fbda2c4ee5c95edd12eff7531f7e1618828bcb11a011b4c1201b676d043f"),
            "DEMOM-0258": (26229, "7c99f701",
                           "0aa4d5a2e5b345d07acd4fd21a2ac55b674c71103231c909d4b8209489959758"),
            "DEMOM-0259": (26647, "db6fc522",
                           "ce9e8a5ebd3a92731149032b7b002d4d90c68727e27cf5aed80084e2e5cc6a1b"),
            "DEMOM-0260": (33334, "eeb01da1",
                           "ffc0ea10f88fbd5746667627f6c83c4b06a8edcb33061176b5e644ebafe37141"),
            "DEMOM-0261": (18706, "695d7138",
                           "e253a01b3268bfd82439bb00939a245cdff5ef8fbce437d78c7df02964aef8b5"),
            "DEMOM-0262": (23721, "98a7075a",
                           "5e4e6db27a6ac6406bc5fdbe5803e715c072f7e85605a43f0a2f4baae8136f4f"),
            "DEMOM-0263": (21214, "f53454e3",
                           "c46d7dbf1171964467ae4a2654b07e2206372bebc37721ea673ff238f0db51f4"),
            "DEMOM-0264": (23303, "fc87de43",
                           "11d1dc9f3a5c44880f09934f9c33c157b7ffc32757ed2bec067d546b321898e8"),
        }
        scene_crcs = {7691: 0x9e779d51, 7692: 0xd9d7e781, 7693: 0xe4b7ce31,
                      7694: 0x56971221, 7695: 0x6bf73b91, 7696: 0x2c574141,
                      7697: 0x113768f1, 7699: 0xae07d690,
                      7701: 0x1f0fc72d, 7702: 0x58afbdfd}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/demoman/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc, scene_crcs[number])
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/events.txt#Rule DemomanMvmResurrected",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("#L366-L420", row["ownership_evidence"])

    def test_demoman_mvm_resurrect_take11_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        # The eleventh take was split into group .02 because the family has
        # eleven takes and each group holds at most ten exact paths.
        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.demoman_mvm_resurrect.02"}
        expected = {"DEMOM-0265": (7698, "demoman_mvm_resurrect11")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "demoman", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule DemomanMvmResurrected\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse DemomanMvmResurrected\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1), r"criteria\s+ConceptMvMResurrected\s+IsDemoman\b")
        self.assertIn("Response DemomanMvmResurrected", rule.group(1))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/demoman/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc, 0x9367ff20)
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                self.assertEqual(len(raw), 26647)
                self.assertEqual(f"{zlib.crc32(raw):08x}", "01389cc2")
                self.assertEqual(hashlib.sha256(raw).hexdigest(),
                                 "c0fbf7f86d1b1ab27bd646b392c0afac42099a7011ec3655ad4583e3f497f8a1")
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/events.txt#Rule DemomanMvmResurrected",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("#L366-L420", row["ownership_evidence"])

    def test_engineer_mvm_ask_ready_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_ask_ready.01"}
        expected = {"ENGIN-0319": (4103, "engineer_mvm_ask_ready01"),
                    "ENGIN-0320": (4104, "engineer_mvm_ask_ready02")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        # No talker rule plays this callout: CTFPlayer::PlayReadySound emits
        # "<class>.ReadyMvM" from the readying player's own entity in Mann vs.
        # Machine, so the line is the player's engineer voice, not a robot's.
        player_bytes = (ROOT / "input/scripts/game_sounds_player.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(player_bytes):08x}", "e2e3b64a")
        player = Keyvalues.parse(player_bytes.decode("utf-8"))
        ready_mvm = player.find_key("Engineer.ReadyMvM")
        ready_waves = [leaf.value for leaf in ready_mvm.iter_tree() if leaf.name == "wave"]
        self.assertIn("vo/engineer_mvm_ask_ready01.mp3", ready_waves)
        self.assertIn("vo/engineer_mvm_ask_ready02.mp3", ready_waves)
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        wave_bytes = {
            "ENGIN-0319": (23721, "7de4d4a3",
                           "5deb3664ffce0426312d394a48a2b25dba0815a7d3b6335713f30da376518be2"),
            "ENGIN-0320": (17870, "4e55027e",
                           "678aadb878b0fc7e150419ba308a6a81d943c4b5c2480172dca812ca8ed69668"),
        }
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/player/engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 "input/scripts/game_sounds_player.txt#Engineer.Ready;"
                                 "input/scripts/game_sounds_player.txt#Engineer.ReadyComp;"
                                 "input/scripts/game_sounds_player.txt#Engineer.ReadyMvM;"
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/game_sounds_player.txt#Engineer.ReadyMvM",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/player/engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/tf_player.cpp#L22398-L22423",
                              row["ownership_evidence"])
                self.assertIn("src/game/shared/tf/tf_gamerules.cpp#L7886-L7910",
                              row["ownership_evidence"])

    def test_engineer_mvm_bomb_destroyed_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_bomb_destroyed.01"}
        expected = {"ENGIN-0321": (4144, "engineer_mvm_bomb_destroyed01"),
                    "ENGIN-0322": (4145, "engineer_mvm_bomb_destroyed02")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        # The MvM bomb is a capture-flag entity: when it is dropped in Mann vs.
        # Machine, CCaptureFlag::Drop applies ConceptMvMBombDropped to every
        # human PVE defender (TF_TEAM_PVE_DEFENDERS), and the talker rule below
        # restricts the response to an Engineer defender.  The line is therefore
        # the player's engineer voice, not a robot's.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMBombDroppedEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMBombDroppedEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMBombDropped\s+5PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMBombDroppedEngineer", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4144.vcd",
                          "scenes/Player/Engineer/low/4145.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0321": (22885, "4f763aec",
                           "338f676b6f8e11426550db377474d3aac217ddf349261cca9ac5f48515d5ecfd"),
            "ENGIN-0322": (21214, "5fe10488",
                           "98876b36f043fade72b01ebbcca0b60a66531952aac01a2e5df58b3c0551790a"),
        }
        scene_crcs = {(4144, "low"): 0x58550515, (4144, "high"): 0x99148f90,
                      (4145, "low"): 0x65352ca5, (4145, "high"): 0xa474a620}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMBombDroppedEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/tf/entity_capture_flag.cpp#L2128-L2131",
                              row["ownership_evidence"])

    def test_engineer_mvm_bomb_see_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_bomb_see.01"}
        # Scene 4138.vcd is absent from scenes.image in both LODs, so the
        # response scene sets are 4136.vcd (pickup) and 4137/4139.vcd (first
        # pickup).  The MvM bomb is a capture-flag entity: when a non-miniboss
        # human PVE defender picks it up, CCaptureFlag::PickUp applies
        # ConceptMvMFirstBombPickup (from home) or ConceptMvMBombPickup
        # (otherwise) to TF_TEAM_PVE_DEFENDERS, and the talker rules below
        # restrict the responses to an Engineer defender.  The lines are
        # therefore the player's engineer voice, not a robot's.
        expected = {"ENGIN-0323": (4136, "engineer_mvm_bomb_see01",
                                   "MvMBombPickupEngineer"),
                    "ENGIN-0324": (4137, "engineer_mvm_bomb_see02",
                                   "MvMFirstBombPickupEngineer"),
                    "ENGIN-0325": (4139, "engineer_mvm_bomb_see03",
                                   "MvMFirstBombPickupEngineer")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMBombPickupEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMBombPickupEngineer\s*\{([^}]+)\}", talker)
        first_rule = re.search(r"\bRule MvMFirstBombPickupEngineer\s*\{([^}]+)\}", talker)
        first_response = re.search(r"\bResponse MvMFirstBombPickupEngineer\s*\{([^}]+)\}", talker)
        for part in (rule, response, first_rule, first_response):
            self.assertIsNotNone(part)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMBombPickup\s+5PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMBombPickupEngineer", rule.group(1))
        self.assertRegex(first_rule.group(1),
                         r"criteria\s+ConceptMvMFirstBombPickup\s+5PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMFirstBombPickupEngineer", first_rule.group(1))
        # The responses are the complete scene sets for these class callouts.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4136.vcd"])
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', first_response.group(1)),
                         ["scenes/Player/Engineer/low/4137.vcd",
                          "scenes/Player/Engineer/low/4139.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0323": (16198, "3a638d26",
                           "f27520004b380914a9133978839ee96f073f82e6f36dc155f4f993b58fc8158a"),
            "ENGIN-0324": (21632, "bf6ac8c6",
                           "7e8279fa12f8af1cf5a856f835ff8df380fc3c7b578a12b1b70c432af4b3e157"),
            "ENGIN-0325": (24975, "8a87e26b",
                           "4b9fd587de3a6c37912c0f3cd88ac63c71f3ab709fef9f7f5891adf934b2ebc9"),
        }
        scene_crcs = {(4136, "low"): 0x3f9066cd, (4136, "high"): 0xfed1ec48,
                      (4137, "low"): 0x02f04f7d, (4137, "high"): 0xc3b1c5f8,
                      (4139, "low"): 0xbdc0f11c, (4139, "high"): 0x7c817b99}
        for line_id, (number, event_name, rule_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn(f"input/scripts/talker/engineer.txt#Rule {rule_name}",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("#L1461-L1485", row["ownership_evidence"])

    def test_engineer_mvm_bomb_upgrade_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_bomb_upgrade.01"}
        # The MvM bomb is a bot-carried capture flag: when the carrier's
        # upgrade timer fires, the deliver-flag bot behavior applies
        # ConceptMvMBombCarrierUpgrade1/2 to TF_TEAM_PVE_DEFENDERS, and the
        # talker rules below restrict the responses to an Engineer defender.
        # The lines are therefore the player's engineer voice, not a robot's.
        expected = {"ENGIN-0326": (4140, "engineer_mvm_bomb_upgrade01",
                                   "MvMBombCarrierUpgrade1Engineer"),
                    "ENGIN-0327": (4141, "engineer_mvm_bomb_upgrade02",
                                   "MvMBombCarrierUpgrade2Engineer")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMBombCarrierUpgrade1Engineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMBombCarrierUpgrade1Engineer\s*\{([^}]+)\}", talker)
        second_rule = re.search(r"\bRule MvMBombCarrierUpgrade2Engineer\s*\{([^}]+)\}", talker)
        second_response = re.search(r"\bResponse MvMBombCarrierUpgrade2Engineer\s*\{([^}]+)\}", talker)
        for part in (rule, response, second_rule, second_response):
            self.assertIsNotNone(part)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMBombCarrierUpgrade1\s+5PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMBombCarrierUpgrade1Engineer", rule.group(1))
        self.assertRegex(second_rule.group(1),
                         r"criteria\s+ConceptMvMBombCarrierUpgrade2\s+5PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMBombCarrierUpgrade2Engineer", second_rule.group(1))
        # The responses are the complete scene sets for these class callouts.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4140.vcd"])
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', second_response.group(1)),
                         ["scenes/Player/Engineer/low/4141.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0326": (35842, "10d5d9a1",
                           "cbab5e14a19f518b789571003fe641eb446ff322cf66afb21dac75261c15db79"),
            "ENGIN-0327": (40440, "2ae55792",
                           "5a8c929603204016192c8ef9d628ee12aa5ae187a0d24980ce9fc6af5a63aec7"),
        }
        scene_crcs = {(4140, "low"): 0xadd5a3d5, (4140, "high"): 0x6c942950,
                      (4141, "low"): 0x90b58a65, (4141, "high"): 0x51f400e0}
        for line_id, (number, event_name, rule_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn(f"input/scripts/talker/engineer.txt#Rule {rule_name}",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("#L124-L138" if line_id == "ENGIN-0326" else "#L141-L170",
                              row["ownership_evidence"])

    def test_engineer_mvm_class_is_dead_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_class_is_dead.01"}
        # Each take answers one victim class: 4110.vcd (Scout) through
        # 4118.vcd (Engineer) in the order the talker file lists the rules.
        expected = {"ENGIN-0328": (4110, "engineer_mvm_class_is_dead01", "Scout"),
                    "ENGIN-0329": (4111, "engineer_mvm_class_is_dead02", "Spy"),
                    "ENGIN-0330": (4112, "engineer_mvm_class_is_dead03", "Heavy"),
                    "ENGIN-0331": (4113, "engineer_mvm_class_is_dead04", "Soldier"),
                    "ENGIN-0332": (4114, "engineer_mvm_class_is_dead05", "Medic"),
                    "ENGIN-0333": (4115, "engineer_mvm_class_is_dead06", "Demoman"),
                    "ENGIN-0334": (4116, "engineer_mvm_class_is_dead07", "Pyro"),
                    "ENGIN-0335": (4117, "engineer_mvm_class_is_dead08", "Sniper"),
                    "ENGIN-0336": (4118, "engineer_mvm_class_is_dead09", "Engineer")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        # CTFPlayer::Event_Killed speaks MP_CONCEPT_MVM_DEFENDER_DIED to every
        # human PVE defender when a defender dies (with the victim's class as
        # the victimclass parameter), and the talker rules below restrict the
        # responses to an Engineer defender.  The lines are therefore the
        # player's engineer voice, not a robot's.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        for line_id, (number, event_name, victim) in expected.items():
            rule_name = f"MvMDefenderDied{victim}Engineer"
            rule = re.search(rf"\bRule {rule_name}\s*\{{([^}}]+)\}}", talker)
            response = re.search(rf"\bResponse {rule_name}\s*\{{([^}}]+)\}}", talker)
            self.assertIsNotNone(rule, line_id)
            self.assertIsNotNone(response, line_id)
            self.assertRegex(rule.group(1),
                             rf"criteria\s+ConceptMvMDefenderDied\s+50PercentChance\s+"
                             rf"IsMvMDefender\s+IsVictim{victim}\s+IsEngineer\b")
            self.assertIn(f"Response {rule_name}", rule.group(1))
            # Each response is the single scene for this victim class.
            self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                             [f"scenes/Player/Engineer/low/{number}.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0328": (22467, "eadef702",
                           "1f72916fe3ecb0f34206811ffb3ab8befe3448f595629e40f152dd54a7934e24"),
            "ENGIN-0329": (26647, "36b1c2c0",
                           "76d1deca40937ffdcd6ce7af6d44d465df6377a6b477c9662ad5ccea0609a3e2"),
            "ENGIN-0330": (22467, "16734edb",
                           "455a294404f524c4ab34ef7a33c76928e2f2323c3bdfa8c83f12e51fc5499cd6"),
            "ENGIN-0331": (22885, "d837d264",
                           "20707c2a5a148c7e60c705b9e8cb860a4097905ba8baaf3cd5d94a660ea49e4a"),
            "ENGIN-0332": (20378, "25d69302",
                           "52efffcc56fc8366dd8be59dc875dd7ee0af41aae139ce9f8dec77983ea1533a"),
            "ENGIN-0333": (21632, "4db7d403",
                           "0fb00caa10682042ae1194e0b1467d07251c8a407a6439129ab4e2823838ce89"),
            "ENGIN-0334": (22885, "37a5542e",
                           "c1e37aab4400e87e1a3c0aecdb2d56f556c1889ce94bcc25b89c5da89333ad15"),
            "ENGIN-0335": (26229, "a56264d3",
                           "d0cd51047733d42488bffcb195c1fdbede337f9e24899d844091ee6d46aa9963"),
            "ENGIN-0336": (26647, "be53d7e8",
                           "1b9e0054c1bc64850d86d9c1413f523f096144047e40fe3df86d2cf07b339245"),
        }
        scene_crcs = {(4110, "low"): 0xfd183266, (4110, "high"): 0x3c59b8e3,
                      (4111, "low"): 0xc0781bd6, (4111, "high"): 0x01399153,
                      (4112, "low"): 0x87d86106, (4112, "high"): 0x4699eb83,
                      (4113, "low"): 0xbab848b6, (4113, "high"): 0x7bf9c233,
                      (4114, "low"): 0x089894a6, (4114, "high"): 0xc9d91e23,
                      (4115, "low"): 0x35f8bd16, (4115, "high"): 0xf4b93793,
                      (4116, "low"): 0x7258c7c6, (4116, "high"): 0xb3194d43,
                      (4117, "low"): 0x4f38ee76, (4117, "high"): 0x8e7964f3,
                      (4118, "low"): 0xcd6879a7, (4118, "high"): 0x0c29f322}
        for line_id, (number, event_name, victim) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn(f"input/scripts/talker/engineer.txt#Rule MvMDefenderDied{victim}Engineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/tf_player.cpp#L12841-L12874",
                              row["ownership_evidence"])

    def test_engineer_mvm_close_call_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_close_call.01"}
        expected = {"ENGIN-0337": (4143, "engineer_mvm_close_call01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        # The talker rule below restricts the response to an Engineer MvM
        # defender, so the line is the player's engineer voice, not a robot's.
        # The pinned SDK snapshot only defines MP_CONCEPT_MVM_CLOSE_CALL
        # (mp_shareddefs) and never applies it in C++; the concept string is
        # present in the shipped game binaries, so the trigger itself is not
        # provable from the pinned source, but the rule/scene/wave chain is.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMCloseCallEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMCloseCallEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMCloseCall\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMCloseCallEngineer", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4143.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0337": (39604, "1c99d858",
                           "760e430029cf147777aadab23d316b9a4cf204ba3ee0afa61fdfab00dbcdfa58"),
        }
        scene_crcs = {(4143, "low"): 0xea75d905, (4143, "high"): 0x2b345380}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMCloseCallEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L138", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L129", row["ownership_evidence"])

    def test_engineer_mvm_collect_credits_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_collect_credits.01"}
        # The response is the complete scene set for this class callout:
        # 4128.vcd plays take01, 4129.vcd take02 and 4130.vcd take03.
        expected = {"ENGIN-0338": (4128, "engineer_mvm_collect_credits01"),
                    "ENGIN-0339": (4129, "engineer_mvm_collect_credits02"),
                    "ENGIN-0340": (4130, "engineer_mvm_collect_credits03")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        # The talker rule below restricts the response to an Engineer MvM
        # defender, so the lines are the player's engineer voice, not a
        # robot's.  The pinned SDK snapshot defines
        # MP_CONCEPT_MVM_ENCOURAGE_MONEY (mp_shareddefs) but never applies it
        # in C++; the concept string is present in the shipped game binaries,
        # so the trigger itself is not provable from the pinned source, but
        # the rule/scene/wave chain is.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMEncourageMoneyEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMEncourageMoneyEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMEncourageMoney\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMEncourageMoneyEngineer", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4128.vcd",
                          "scenes/Player/Engineer/low/4129.vcd",
                          "scenes/Player/Engineer/low/4130.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0338": (36260, "830e7c9b",
                           "7db740af394e2b0faf0afd4d6659c1e1db009e9452edc99b60e614e58d4c687d"),
            "ENGIN-0339": (20378, "63fc92a4",
                           "3f83716a2f262f36b40e6023566c0763f10b96a441ca528d74b5798d07b2b10a"),
            "ENGIN-0340": (46291, "9b16b258",
                           "d01cc247c543ec1f75e53ee9e989e862061224dc16082786eaba312d6828b99b"),
        }
        scene_crcs = {(4128, "low"): 0x4bfc0b09, (4128, "high"): 0x8abd818c,
                      (4129, "low"): 0x769c22b9, (4129, "high"): 0xb7dda83c,
                      (4130, "low"): 0xb0d0936d, (4130, "high"): 0x719119e8}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMEncourageMoneyEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L130", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L121", row["ownership_evidence"])

    def test_engineer_mvm_encourage_upgrade_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_encourage_upgrade.01"}
        # The response is the complete scene set for this class callout:
        # 4135.vcd plays take01.
        expected = {"ENGIN-0341": (4135, "engineer_mvm_encourage_upgrade01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        # The talker rule below restricts the response to an Engineer MvM
        # defender, so the line is the player's engineer voice, not a
        # robot's.  The pinned SDK snapshot defines
        # MP_CONCEPT_MVM_ENCOURAGE_UPGRADE (mp_shareddefs) but never applies it
        # in C++; the concept string is present in the shipped game binaries,
        # so the trigger itself is not provable from the pinned source, but
        # the rule/scene/wave chain is.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMEncourageUpgradeEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMEncourageUpgradeEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMEncourageUpgrade\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMEncourageUpgradeEngineer", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4135.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0341": (45873, "e92d7630",
                           "c3c589dfcd7f24b222307f34c8abed86e05a265a1dbcf77891a3e51356aa7b82"),
        }
        scene_crcs = {(4135, "low"): 0x78301c1d, (4135, "high"): 0xb9719698}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMEncourageUpgradeEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L132", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L123", row["ownership_evidence"])

    def test_engineer_mvm_get_upgrade_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_get_upgrade.01"}
        # The response is the complete scene set for this class callout:
        # 4131.vcd plays take01 and 4133.vcd plays take02.
        expected = {"ENGIN-0342": (4131, "engineer_mvm_get_upgrade01"),
                    "ENGIN-0343": (4133, "engineer_mvm_get_upgrade02")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        # The MvM upgrade purchase ends with the client command
        # "MvM_UpgradesDone": in Mann vs. Machine, when the player purchased at
        # least one upgrade, CTFGameRules::ClientCommandKeyValues speaks
        # MP_CONCEPT_MVM_UPGRADE_COMPLETE from the player's own entity, and the
        # talker rule below restricts the response to an Engineer defender.
        # The lines are therefore the player's engineer voice, not a robot's.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMUpgradeCompleteEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMUpgradeCompleteEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMUpgradeComplete\s+5PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMUpgradeCompleteEngineer", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4131.vcd",
                          "scenes/Player/Engineer/low/4133.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0342": (36260, "0e883008",
                           "5af1e4be971d70fcba85f5aad59709a569d940e74ed3fb72cab3a66c5a39144f"),
            "ENGIN-0343": (42112, "ffbc66b0",
                           "48fa0cabb79f2adf1d6f11d6c014fe29c1f660e1aa0e4e8523c9be1f80022342"),
        }
        scene_crcs = {(4131, "low"): 0x8db0badd, (4131, "high"): 0x4cf13058,
                      (4133, "low"): 0xf770e9bd, (4133, "high"): 0x36316338}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                if line_id == "ENGIN-0342":
                    # Two taunt events reuse the same take01 wave; only the MvM
                    # event is this line's ownership evidence.
                    self.assertEqual(row["source_wave_evidence"],
                                     "input/scripts/game_sounds_taunt_workshop.txt"
                                     "#engineer_taunt_bumpkins_banjo_engineer_outro;"
                                     "input/scripts/game_sounds_taunt_workshop.txt"
                                     "#engineer_taunt_flag;"
                                     f"input/scripts/game_sounds_vo.txt#{event_name}")
                else:
                    self.assertEqual(row["source_wave_evidence"],
                                     f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMUpgradeCompleteEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/tf/tf_gamerules.cpp#L15283-L15291",
                              row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L133", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L124", row["ownership_evidence"])

    def test_engineer_mvm_loot_common_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_loot_common.01"}
        expected = {"ENGIN-0347": (7855, "engineer_mvm_loot_common01"),
                    "ENGIN-0348": (7857, "engineer_mvm_loot_common02")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        # The post-game MvM loot view sends the client command "loot_response
        # common" from the viewing player's own entity: CTFPlayer::ClientCommand
        # speaks MP_CONCEPT_MVM_LOOT_COMMON (TLK_MVM_LOOT_COMMON,
        # mp_shareddefs.h#L195), and the talker rule below restricts the
        # response to an Engineer.  The lines are therefore the player's
        # engineer voice, not a robot's.
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule EngineerMvMLootCommon\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse EngineerMvMLootCommon\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1), r"criteria\s+ConceptMvMLootCommon\s+IsEngineer\b")
        self.assertIn("Response EngineerMvMLootCommon", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/player/engineer/low/7855.vcd",
                          "scenes/player/engineer/low/7857.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0347": (45455, "75aade91",
                           "dc881f4b8cc75a05ecf86365bbe6d5819d3627cb8e5f9abac99ff00a0a5726a5"),
            "ENGIN-0348": (19542, "885b2fa7",
                           "f597ccbd888f41e7a3f977ee56cfc2c1fd7b018b8b18d618a94a53189db96eba"),
        }
        scene_crcs = {7855: 0xb57ebd30, 7857: 0xcfbeee50}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/engineer/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc, scene_crcs[number])
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                if line_id == "ENGIN-0347":
                    self.assertEqual(row["source_wave_evidence"],
                                     f"input/scripts/game_sounds_vo.txt#{event_name}")
                else:
                    # One taunt event reuses the same take02 wave; only the MvM
                    # event is this line's ownership evidence.
                    self.assertEqual(row["source_wave_evidence"],
                                     "input/scripts/game_sounds_taunt_workshop.txt"
                                     "#engineer_taunt_flag;"
                                     f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/events.txt#Rule EngineerMvMLootCommon",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/tf_player.cpp#L7956-L7981",
                              row["ownership_evidence"])

    def test_engineer_mvm_loot_godlike_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_loot_godlike.01"}
        # The post-game MvM loot view sends the client command "loot_response
        # ultra_rare" from the viewing player's own entity: CTFPlayer::
        # ClientCommand speaks MP_CONCEPT_MVM_LOOT_ULTRARARE (TLK_MVM_LOOT_
        # ULTRARARE, mp_shareddefs.h#L197), and the talker rule below
        # restricts the response to an Engineer.  The lines are therefore the
        # player's engineer voice, not a robot's.  Scene 8466.vcd plays
        # take03; the scenes exist only in the low LOD.
        expected = {"ENGIN-0349": (7862, "engineer_mvm_loot_godlike01"),
                    "ENGIN-0350": (7863, "engineer_mvm_loot_godlike02"),
                    "ENGIN-0351": (8466, "engineer_mvm_loot_godlike03")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule EngineerMvMLootUltraRare\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse EngineerMvMLootUltraRare\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1), r"criteria\s+ConceptMvMLootUltraRare\s+IsEngineer\b")
        self.assertIn("Response EngineerMvMLootUltraRare", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/player/engineer/low/7862.vcd",
                          "scenes/player/engineer/low/7863.vcd",
                          "scenes/player/engineer/low/8466.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0349": (26229, "2d3650d9",
                           "4040e3aedfd05c1efcc1ba07c953a4722ceca20999da6aa729196fd59568838a"),
            "ENGIN-0350": (18706, "f792d970",
                           "69470a87aaefbbcecb49684b176c4f5d0f1fbfce4864ab6989e680dd35fac3d3"),
            "ENGIN-0351": (24557, "3c93cb5c",
                           "883ffb01d8930a1f1d6796d2f421ddbe46e44759e323576239b2a39cacc21550"),
        }
        scene_crcs = {7862: 0x81ca138e, 7863: 0xbcaa3a3e, 8466: 0x6acacd96}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/engineer/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc, scene_crcs[number])
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/events.txt#Rule EngineerMvMLootUltraRare",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/tf_player.cpp#L7956-L7981",
                              row["ownership_evidence"])

    def test_engineer_mvm_loot_rare_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_loot_rare.01"}
        # The post-game MvM loot view sends the client command "loot_response
        # rare" from the viewing player's own entity: CTFPlayer::ClientCommand
        # speaks MP_CONCEPT_MVM_LOOT_RARE (TLK_MVM_LOOT_RARE,
        # mp_shareddefs.h#L196), and the talker rule below restricts the
        # response to an Engineer.  The lines are therefore the player's
        # engineer voice, not a robot's.  The scenes exist only in the low
        # LOD.
        expected = {"ENGIN-0352": (7859, "engineer_mvm_loot_rare01"),
                    "ENGIN-0353": (7860, "engineer_mvm_loot_rare02"),
                    "ENGIN-0354": (8467, "engineer_mvm_loot_rare03"),
                    "ENGIN-0355": (8468, "engineer_mvm_loot_rare04")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule EngineerMvMLootRare\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse EngineerMvMLootRare\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1), r"criteria\s+ConceptMvMLootRare\s+IsEngineer\b")
        self.assertIn("Response EngineerMvMLootRare", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/player/engineer/low/7859.vcd",
                          "scenes/player/engineer/low/7860.vcd",
                          "scenes/player/engineer/low/8467.vcd",
                          "scenes/player/engineer/low/8468.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0352": (14944, "11d559ee",
                           "16b4a57e2ae635836f051653830763e9471bb207aaea26f7a6cb67b86c1a3c0d"),
            "ENGIN-0353": (17870, "63bc56de",
                           "74a4a30baf2fe280e2148831d1d84371453bd6ce023a220e0297c9aa5eba73b4"),
            "ENGIN-0354": (37096, "067d9dec",
                           "6e96b3940654198df28334833f2c48e3ebe9b117570ca1502aec1eee7a190788"),
            "ENGIN-0355": (17870, "6014224b",
                           "1216be70e1798f1727eff9fa7e3a842fabf8462cd9c445c2688185b2eba92a88"),
        }
        scene_crcs = {7859: 0x708e5031, 7860: 0xfb0a40ee,
                      8467: 0x57aae426, 8468: 0xd5fa73f7}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/engineer/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc, scene_crcs[number])
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                if line_id == "ENGIN-0354":
                    # One taunt event reuses the same take03 wave; only the MvM
                    # event is this line's ownership evidence.
                    self.assertEqual(row["source_wave_evidence"],
                                     "input/scripts/game_sounds_taunt_workshop.txt"
                                     "#engie_taunt_commending_clap_A;"
                                     f"input/scripts/game_sounds_vo.txt#{event_name}")
                else:
                    self.assertEqual(row["source_wave_evidence"],
                                     f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/events.txt#Rule EngineerMvMLootRare",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/tf_player.cpp#L7956-L7981",
                              row["ownership_evidence"])

    def test_engineer_mvm_mannhattan_gate_atk_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_mannhattan_gate_atk.01"}
        # The response scene order (7866, 7867, 8469) matches the take
        # numbers: 7866.vcd plays take01, 7867.vcd take02 and 8469.vcd
        # take03.
        expected = {"ENGIN-0356": (7866, "engineer_mvm_mannhattan_gate_atk01"),
                    "ENGIN-0357": (7867, "engineer_mvm_mannhattan_gate_atk02"),
                    "ENGIN-0358": (8469, "engineer_mvm_mannhattan_gate_atk03")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        # When a bot starts opening a gate door on mvm_mannhattan,
        # CTriggerTimerDoor::OnStartCapture calls
        # RandomPlayersSpeakConceptIfAllowed(MP_CONCEPT_MANNHATTAN_GATE_ATK,
        # 1, TF_TEAM_RED), i.e. a random red-team (human PVE defender)
        # player, and the talker rule below restricts the response to an
        # Engineer.  The lines are therefore the player's engineer voice,
        # not a robot's.  The helper is not defined in the pinned snapshot,
        # but the call site and the concept definition are.  The scenes
        # exist only in the low LOD.
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule EngineerMannhattanGateAttack\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse EngineerMannhattanGateAttack\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMannhattanGateAttack\s+"
                         r"NotMannhattanGateAttackCooldown\s+IsEngineer\b")
        self.assertIn("Response EngineerMannhattanGateAttack", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/player/engineer/low/7866.vcd",
                          "scenes/player/engineer/low/7867.vcd",
                          "scenes/player/engineer/low/8469.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0356": (26229, "e719e2d2",
                           "aae584fe99e15f8ff72ed51506553e321d25fae16e39d68c3200a1899c2e1e2a"),
            "ENGIN-0357": (33752, "18410c29",
                           "0b5fb7158348bfb9deb1ad5fd1199f3c7fceff345bd9e27f23928aee08959d23"),
            "ENGIN-0358": (29573, "bad1febd",
                           "0dc4a98cd89a07ab4319d91f81429bcff32ccad03fc06e1275e571e82b232a90"),
        }
        scene_crcs = {7866: 0x744ab54e, 7867: 0x492a9cfe, 8469: 0xe89a5a47}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/engineer/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc, scene_crcs[number])
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/events.txt#Rule EngineerMannhattanGateAttack",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/tf_triggers.cpp#L310-L318",
                              row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L192", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L183", row["ownership_evidence"])

    def test_engineer_mvm_mannhattan_gate_take_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_mannhattan_gate_take.01"}
        expected = {"ENGIN-0359": (7868, "engineer_mvm_mannhattan_gate_take01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        # When a bot finishes opening a gate door on mvm_mannhattan,
        # CTriggerTimerDoor::OnEndCapture calls
        # RandomPlayersSpeakConceptIfAllowed(MP_CONCEPT_MANNHATTAN_GATE_TAKE,
        # 1, TF_TEAM_RED), i.e. a random red-team (human PVE defender)
        # player, and the talker rule below restricts the response to an
        # Engineer.  The line is therefore the player's engineer voice,
        # not a robot's.  The helper is not defined in the pinned snapshot,
        # but the call site and the concept definition are.  The scene
        # exists only in the low LOD.
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule EngineerMannhattanGateTake\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse EngineerMannhattanGateTake\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMannhattanGateTake\s+IsEngineer\b")
        self.assertIn("Response EngineerMannhattanGateTake", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/player/engineer/low/7868.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0359": (40858, "8e1fd60a",
                           "90c64ba665a21c723cb0a324046b37f05a8094a14ebb07433fcb90de37552c34"),
        }
        scene_crcs = {7868: 0xcb7a0b2f}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/engineer/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc, scene_crcs[number])
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/events.txt#Rule EngineerMannhattanGateTake",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/tf_triggers.cpp#L324-L332",
                              row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L193", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L184", row["ownership_evidence"])

    def test_engineer_mvm_resurrect_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_resurrect.01"}
        # When a medic revives a fallen MvM player at the tombstone marker,
        # CTFReviveMarker::ReviveOwner speaks MP_CONCEPT_RESURRECTED
        # ("TLK_RESURRECTED") from the revived player's own entity, and the
        # talker rule below restricts the response to an Engineer.  The lines
        # are therefore the player's engineer voice, not a robot's.  The
        # response is the complete scene set for this class callout; the
        # scenes exist only in the low LOD.
        expected = {"ENGIN-0360": (7848, "engineer_mvm_resurrect01"),
                    "ENGIN-0361": (7850, "engineer_mvm_resurrect02"),
                    "ENGIN-0362": (7854, "engineer_mvm_resurrect03")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/events.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "13b65df2")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule EngineerMvmResurrected\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse EngineerMvmResurrected\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1), r"criteria\s+ConceptMvMResurrected\s+IsEngineer\b")
        self.assertIn("Response EngineerMvmResurrected", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/player/engineer/low/7848.vcd",
                          "scenes/player/engineer/low/7850.vcd",
                          "scenes/player/engineer/low/7854.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0360": (25811, "ec51503d",
                           "fe1c23d2ce2b47f20508abfbe2890a04a918b304ac2a66744d6eda7518336f3f"),
            "ENGIN-0361": (35424, "4ab0d713",
                           "cf20edad882a06c26070af1bff80014863f0f020794fd252097d6a1e78af65d1"),
            "ENGIN-0362": (42529, "cc964257",
                           "b6377dad6ec77ed009032b733505c526c315b91ee1222ca3f7a87d092eacd8c0"),
        }
        scene_crcs = {7848: 0x86b2aa24, 7850: 0x7d9e3240, 7854: 0x881e9480}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                scene_path = f"scenes/player/engineer/low/{number}.vcd"
                self.assertIn(f'"{scene_path}"', response.group(1))
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scene_crc, scene_crcs[number])
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/events.txt#Rule EngineerMvmResurrected",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#{scene_path}",
                              row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("#L366-L420", row["ownership_evidence"])

    def test_engineer_mvm_robot_sapped_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_robot_sapped.01"}
        # When a robot is sapped, the talker criterion ConceptMvMSappedRobot
        # (response_rules.txt binds it to the C++ concept string
        # "TLK_MVM_SAPPED_ROBOT") drives the rule below, which restricts the
        # response to an Engineer MvM defender.  The lines are therefore the
        # player's engineer voice, not a robot's.  The pinned SDK snapshot
        # only defines MP_CONCEPT_MVM_SAPPED_ROBOT (mp_shareddefs) and never
        # applies it in C++; the trigger itself is not provable from the
        # pinned source, but the rule/scene/wave chain is.  The response
        # scene order (4121, 4122) matches the take numbers.
        expected = {"ENGIN-0363": (4121, "engineer_mvm_robot_sapped01"),
                    "ENGIN-0364": (4122, "engineer_mvm_robot_sapped02")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMSappedRobotEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMSappedRobotEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMSappedRobot\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMSappedRobotEngineer", rule.group(1))
        # The response is the complete scene set for this class callout.
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4121.vcd",
                          "scenes/Player/Engineer/low/4122.vcd"])
        # The talker criterion binds to the C++ concept string.
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMSappedRobot" "Concept" "TLK_MVM_SAPPED_ROBOT"',
                      rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0363": (23721, "4bf5ec23",
                           "a224626d59209c28f3fece03937b8cba0a9457544b1d272d6e65545a72a7da1b"),
            "ENGIN-0364": (35842, "528d9bf5",
                           "4741f7c619d76602c3f06714f96761ea9d2ac734235d2e9e180931305ef02c8d"),
        }
        scene_crcs = {(4121, "low"): 0x46ec6978, (4121, "high"): 0x87ade3fd,
                      (4122, "low"): 0x014c13a8, (4122, "high"): 0xc00d992d}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMSappedRobotEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L138", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L129", row["ownership_evidence"])

    def test_engineer_mvm_say_ready_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_say_ready.01"}
        expected = {"ENGIN-0365": (4106, "engineer_mvm_say_ready01"),
                    "ENGIN-0366": (4107, "engineer_mvm_say_ready02")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        # No talker rule plays this callout: CTFPlayer::PlayReadySound emits
        # "<class>.ReadyMvM" from the readying player's own entity in Mann vs.
        # Machine, and the Engineer.ReadyMvM event's rndwave list includes the
        # say_ready waves, so the line is the player's engineer voice, not a
        # robot's.
        player_bytes = (ROOT / "input/scripts/game_sounds_player.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(player_bytes):08x}", "e2e3b64a")
        player = Keyvalues.parse(player_bytes.decode("utf-8"))
        ready_mvm = player.find_key("Engineer.ReadyMvM")
        ready_waves = [leaf.value for leaf in ready_mvm.iter_tree() if leaf.name == "wave"]
        self.assertIn("vo/engineer_mvm_say_ready01.mp3", ready_waves)
        self.assertIn("vo/engineer_mvm_say_ready02.mp3", ready_waves)
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        wave_bytes = {
            "ENGIN-0365": (19124, "d5fc26f5",
                           "f23b7b6cddfff2794d9e286a483491d1ee569f84c49e9343681ca3e7bbaca114"),
            "ENGIN-0366": (24975, "479d732c",
                           "414a1074f3e8ba4bce811bb746ee1671424caa1e52a69cef1277aaca2f932f1e"),
        }
        scene_crcs = {(4106, "low"): 0xb9041463, (4106, "high"): 0x78459ee6,
                      (4107, "low"): 0x84643dd3, (4107, "high"): 0x4525b756}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/player/engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 "input/scripts/game_sounds_player.txt#Engineer.Ready;"
                                 "input/scripts/game_sounds_player.txt#Engineer.ReadyComp;"
                                 "input/scripts/game_sounds_player.txt#Engineer.ReadyMvM;"
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/game_sounds_player.txt#Engineer.ReadyMvM",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/player/engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/tf_player.cpp#L22398-L22423",
                              row["ownership_evidence"])
                self.assertIn("src/game/shared/tf/tf_gamerules.cpp#L7886-L7910",
                              row["ownership_evidence"])

    def test_engineer_mvm_sentry_buster_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_sentry_buster.01"}
        # CMissionPopulator::UpdateMissionDestroySentries asks every PVE
        # defender to speak ConceptMvMSentryBuster when a sentry-busting squad
        # spawns, and CTFBotMissionSuicideBomber::Detonate asks for
        # ConceptMvMSentryBusterDown when a killed buster fails to destroy the
        # sentry.  Both talker rules restrict the response to an Engineer MvM
        # defender, so the lines are the player's engineer voice, not a
        # robot's.  The response scene order (4155, 4156) matches the take
        # numbers.
        expected = {"ENGIN-0367": (4155, "engineer_mvm_sentry_buster01",
                                   "MvMSentryBuster", "50PercentChance",
                                   "ConceptMvMSentryBuster"),
                    "ENGIN-0368": (4156, "engineer_mvm_sentry_buster02",
                                   "MvMSentryBusterDown", "20PercentChance",
                                   "ConceptMvMSentryBusterDown")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual(row["disposition"], "source_verified_owner_pending_adoption")
            self.assertEqual(row["performer"], "engineer")
            # Source adjudication cannot silently adopt a production DSP recipe.
            self.assertEqual(row["current_variant"], "mvm_normal")
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        for line_id, (number, event_name, rule_name, chance, concept) in expected.items():
            rule = re.search(rf"\bRule {rule_name}Engineer\s*\{{([^}}]+)\}}", talker)
            response = re.search(rf"\bResponse {rule_name}Engineer\s*\{{([^}}]+)\}}", talker)
            self.assertIsNotNone(rule, line_id)
            self.assertIsNotNone(response, line_id)
            self.assertRegex(rule.group(1),
                             rf"criteria\s+{concept}\s+{chance}\s+"
                             rf"IsMvMDefender\s+IsEngineer\b")
            self.assertIn(f"Response {rule_name}Engineer", rule.group(1))
            # Each response is the single scene for this take.
            self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                             [f"scenes/Player/Engineer/low/{number}.vcd"])
        # The talker criteria bind to the C++ concept strings.
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        rules = rules_bytes.decode("utf-8")
        self.assertIn('criterion "ConceptMvMSentryBuster" "Concept" "TLK_MVM_SENTRY_BUSTER"',
                      rules)
        self.assertIn('criterion "ConceptMvMSentryBusterDown" "Concept" "TLK_MVM_SENTRY_BUSTER_DOWN"',
                      rules)
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0367": (28737, "4b3290f0",
                           "570ab98041020ac000ac3fa92e8759cca662a9c0524be41f2fcca1e71d038761"),
            "ENGIN-0368": (28319, "97c0a15e",
                           "28238a049af170887fbb2ea715bb56a8cae14b898c312bf03398eefd461857e3"),
        }
        scene_crcs = {(4155, "low"): 0xae69ff00, (4155, "high"): 0x6f287585,
                      (4156, "low"): 0xe9c985d0, (4156, "high"): 0x28880f55}
        for line_id, (number, event_name, rule_name, chance, concept) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn(f"input/scripts/talker/engineer.txt#Rule {rule_name}Engineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                if rule_name.endswith("Down"):
                    self.assertIn("src/game/server/tf/bot/behavior/missions/"
                                  "tf_bot_mission_suicide_bomber.cpp#L235-L255",
                                  row["ownership_evidence"])
                    self.assertIn("src/game/shared/mp_shareddefs.h#L127",
                                  row["ownership_evidence"])
                    self.assertIn("src/game/shared/mp_shareddefs.cpp#L118",
                                  row["ownership_evidence"])
                else:
                    self.assertIn("src/game/server/tf/player_vs_environment/"
                                  "tf_populators.cpp#L519-L655", row["ownership_evidence"])
                    self.assertIn("src/game/shared/mp_shareddefs.h#L126",
                                  row["ownership_evidence"])
                    self.assertIn("src/game/shared/mp_shareddefs.cpp#L117",
                                  row["ownership_evidence"])

    def test_engineer_mvm_sniper_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_sniper.01"}
        expected = {"ENGIN-0369": (4120, "engineer_mvm_sniper01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        # When the first enemy Sniper bot (MISSION_SNIPER) spawns in Mann vs.
        # Machine, CMissionPopulator::UpdateMission calls
        # HaveAllPlayersSpeakConceptIfAllowed(MP_CONCEPT_MVM_SNIPER_CALLOUT,
        # TF_TEAM_PVE_DEFENDERS), i.e. every human PVE defender, and the talker
        # rule below restricts the response to an Engineer defender.  The line
        # is therefore the player's engineer voice, not a robot's.  The
        # response is the complete scene set for this class callout.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMSniperCalloutEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMSniperCalloutEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMSniperCallout\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMSniperCalloutEngineer", rule.group(1))
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4120.vcd"])
        # The talker criterion binds to the C++ concept string.
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMSniperCallout" "Concept" "TLK_MVM_SNIPER_CALLOUT"',
                      rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0369": (17870, "9cf69a31",
                           "636663bd68d1fbae61168b1f09d185e03c3f0a7e76b69a9a3996efbf2d490264"),
        }
        scene_crcs = {(4120, "low"): 0x7b8c40c8, (4120, "high"): 0xbacdca4d}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMSniperCalloutEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/player_vs_environment/tf_populators.cpp#L805-L818",
                              row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L128", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L119", row["ownership_evidence"])

    def test_engineer_mvm_stand_alone_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_stand_alone.01"}
        expected = {"ENGIN-0370": (4119, "engineer_mvm_stand_alone01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        # When a human PVE defender dies, CTFPlayer::Event_Killed checks
        # whether the defender team is down to a single survivor; if so, that
        # last survivor speaks MP_CONCEPT_MVM_LAST_MAN_STANDING from their own
        # entity.  The talker rule below restricts the response to an Engineer
        # defender, so the line is the player's engineer voice, not a robot's.
        # The response is the complete scene set for this class callout.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMLastManStandingEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMLastManStandingEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMLastManStanding\s+20PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMLastManStandingEngineer", rule.group(1))
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4119.vcd"])
        # The talker criterion binds to the C++ concept string.
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMLastManStanding" "Concept" "TLK_MVM_LAST_MAN_STANDING"',
                      rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0370": (28737, "e4b28b34",
                           "df86eeb66517d7d66549f4aa214a0a5d761d1e71b0b5de1e1b963788a189599b"),
        }
        scene_crcs = {(4119, "low"): 0xf0085017, (4119, "high"): 0x3149da92}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMLastManStandingEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/tf_player.cpp#L12841-L12874",
                              row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L129", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L120", row["ownership_evidence"])

    def test_engineer_mvm_tank_alert_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_tank_alert.01"}
        expected = {"ENGIN-0371": (4146, "engineer_mvm_tank_alert01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        # When a tank boss spawns in Mann vs. Machine, CTFTankBoss::Spawn
        # broadcasts the announcer tank alert and then calls
        # HaveAllPlayersSpeakConceptIfAllowed(MP_CONCEPT_MVM_TANK_CALLOUT,
        # TF_TEAM_PVE_DEFENDERS), i.e. every human PVE defender speaks the
        # concept.  The talker rule below restricts the response to an
        # Engineer defender, so the line is the player's engineer voice, not
        # a robot's.  The response is the complete scene set for this class
        # callout.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMTankCalloutEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMTankCalloutEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMTankCallout\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMTankCalloutEngineer", rule.group(1))
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4146.vcd"])
        # The talker criterion binds to the C++ concept string.
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMTankCallout" "Concept" "TLK_MVM_TANK_CALLOUT"',
                      rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0371": (17452, "0e071107",
                           "8421c1a2d6b025c8a275e3db88857626ccc539d84564f6fd100d0a2e5f2ad883"),
        }
        scene_crcs = {(4146, "low"): 0x22955675, (4146, "high"): 0xe3d4dcf0}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMTankCalloutEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/player_vs_environment/"
                              "tf_tank_boss.cpp#L481-L505", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L140", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L131", row["ownership_evidence"])

    def test_engineer_mvm_tank_dead_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_tank_dead.01"}
        expected = {"ENGIN-0372": (4152, "engineer_mvm_tank_dead01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        # When a tank boss is killed by players, CTFTankBoss::Event_Killed
        # calls Explode(), which checks m_bIsPlayerKilled and then calls
        # TFGameRules()->HaveAllPlayersSpeakConceptIfAllowed(
        # MP_CONCEPT_MVM_TANK_DEAD, TF_TEAM_PVE_DEFENDERS), i.e. every human
        # PVE defender speaks the concept.  The talker rule below restricts
        # the response to an Engineer defender, so the line is the player's
        # engineer voice, not a robot's.  The response is the complete scene
        # set for this class callout.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMTankDeadEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMTankDeadEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMTankDead\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMTankDeadEngineer", rule.group(1))
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4152.vcd"])
        # The talker criterion binds to the C++ concept string.
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMTankDead" "Concept" "TLK_MVM_TANK_DEAD"',
                      rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0372": (13690, "74566633",
                           "394d3177b84169007abb1fdaccbc889b6b3bc2e1e64e3168f6ef8484abfd1481"),
        }
        scene_crcs = {(4152, "low"): 0x1c492310, (4152, "high"): 0xdd08a995}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMTankDeadEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/player_vs_environment/"
                              "tf_tank_boss.cpp#L1002-L1005", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L141", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L132", row["ownership_evidence"])

    def test_engineer_mvm_tank_deploy_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_tank_deploy.01"}
        # The scene that speaks this exact wave is 4151 and the only shipped
        # talker rule that plays 4151 is MvMTankDeployingEngineer.
        expected = {"ENGIN-0373": (4151, "engineer_mvm_tank_deploy01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        # CTFTankBoss drops its bomb, emits "MVM.TankDeploy" and calls
        # TFGameRules()->HaveAllPlayersSpeakConceptIfAllowed(
        # MP_CONCEPT_MVM_TANK_DEPLOYING, TF_TEAM_PVE_DEFENDERS), i.e. every
        # human PVE defender speaks the concept.  The talker rule below
        # restricts the response to an Engineer defender, so the line is the
        # player's engineer voice, not a robot's.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMTankDeployingEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMTankDeployingEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMTankDeploying\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMTankDeployingEngineer", rule.group(1))
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4151.vcd"])
        # The talker criterion binds to the C++ concept string.
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMTankDeploying" "Concept" "TLK_MVM_TANK_DEPLOYING"',
                      rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0373": (29155, "48ee24d9",
                           "7bcee62a8cc84aa6ffe783a167aa3b9697a10a050b79cec3fa4c8b82777818ee"),
        }
        scene_crcs = {(4151, "low"): 0x5be959c0, (4151, "high"): 0x9aa8d345}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMTankDeployingEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/player_vs_environment/"
                              "tf_tank_boss.cpp#L829-L836", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L142", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L133", row["ownership_evidence"])

    def test_engineer_mvm_tank_shooting_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_tank_shooting.01"}
        # The wave is spoken by scene 4147, which only MvMAttackTheTankEngineer
        # plays; the shipped family name ("tank_shooting") is the recording
        # label, the actual concept is MP_CONCEPT_MVM_ATTACK_THE_TANK.
        expected = {"ENGIN-0374": (4147, "engineer_mvm_tank_shooting01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMAttackTheTankEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMAttackTheTankEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMAttackTheTank\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMAttackTheTankEngineer", rule.group(1))
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4147.vcd"])
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMAttackTheTank" "Concept" "TLK_MVM_ATTACK_THE_TANK"',
                      rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0374": (23721, "9a336500",
                           "a18ae9c5e7b9d8e2d64477c675c6adb59fab4c2412305d6c14aafc49e2fcabe1"),
        }
        scene_crcs = {(4147, "low"): 0x1ff57fc5, (4147, "high"): 0xdeb4f540}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMAttackTheTankEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L143", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L134", row["ownership_evidence"])

    def test_engineer_mvm_taunt_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_taunt.01"}
        expected = {"ENGIN-0375": (4123, "engineer_mvm_taunt01"),
                    "ENGIN-0376": (4127, "engineer_mvm_taunt02")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        # Both takes are the two scenes in the single MvMTauntEngineer response.
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMTauntEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMTauntEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMTaunt\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMTauntEngineer", rule.group(1))
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4123.vcd",
                          "scenes/Player/Engineer/low/4127.vcd"])
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMTaunt" "Concept" "TLK_MVM_TAUNT"',
                      rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0375": (72623, "66ada94d",
                           "811eb4a445fd0103801a7ce473b193cea3b1c60146e2ae0df6e93f916caed4c0"),
            "ENGIN-0376": (77220, "8c1bb636",
                           "11f502045568918d9ee1484b303137fb214d7843066c82847feca4d3fcffc75f"),
        }
        scene_crcs = {(4123, "low"): 0x3c2c3a18, (4123, "high"): 0xfd6db09d,
                      (4127, "low"): 0xc9ac9cd8, (4127, "high"): 0x08ed165d}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMTauntEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L144", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L135", row["ownership_evidence"])

    def test_engineer_mvm_wave_end_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_wave_end.01"}
        # Seven takes, seven scenes: five belong to MvMWaveWinEngineer and two
        # to MvMWaveLoseEngineer.  The mapping below is derived from which
        # scene actually speaks the wave, not from the take number.
        expected = {
            "ENGIN-0377": (4095, "engineer_mvm_wave_end01", "MvMWaveWinEngineer",
                           "ConceptMvMWaveWin", "TLK_MVM_WAVE_WIN", "win"),
            "ENGIN-0378": (4096, "engineer_mvm_wave_end02", "MvMWaveWinEngineer",
                           "ConceptMvMWaveWin", "TLK_MVM_WAVE_WIN", "win"),
            "ENGIN-0379": (4097, "engineer_mvm_wave_end03", "MvMWaveWinEngineer",
                           "ConceptMvMWaveWin", "TLK_MVM_WAVE_WIN", "win"),
            "ENGIN-0380": (4098, "engineer_mvm_wave_end04", "MvMWaveWinEngineer",
                           "ConceptMvMWaveWin", "TLK_MVM_WAVE_WIN", "win"),
            "ENGIN-0381": (4099, "engineer_mvm_wave_end05", "MvMWaveLoseEngineer",
                           "ConceptMvMWaveLose", "TLK_MVM_WAVE_LOSE", "lose"),
            "ENGIN-0382": (4100, "engineer_mvm_wave_end06", "MvMWaveLoseEngineer",
                           "ConceptMvMWaveLose", "TLK_MVM_WAVE_LOSE", "lose"),
            "ENGIN-0383": (4321, "engineer_mvm_wave_end07", "MvMWaveWinEngineer",
                           "ConceptMvMWaveWin", "TLK_MVM_WAVE_WIN", "win"),
        }
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        responses = {
            "win": ["scenes/Player/Engineer/low/4095.vcd",
                    "scenes/Player/Engineer/low/4096.vcd",
                    "scenes/Player/Engineer/low/4097.vcd",
                    "scenes/Player/Engineer/low/4098.vcd",
                    "scenes/Player/Engineer/low/4321.vcd"],
            "lose": ["scenes/Player/Engineer/low/4099.vcd",
                     "scenes/Player/Engineer/low/4100.vcd"],
        }
        for outcome, scenes_expected in responses.items():
            rule_name = f"MvMWave{outcome.capitalize()}Engineer"
            concept, tlk = (("ConceptMvMWaveWin", "TLK_MVM_WAVE_WIN") if outcome == "win"
                            else ("ConceptMvMWaveLose", "TLK_MVM_WAVE_LOSE"))
            rule = re.search(rf"\bRule {rule_name}\s*\{{([^}}]+)\}}", talker)
            response = re.search(rf"\bResponse {rule_name}\s*\{{([^}}]+)\}}", talker)
            self.assertIsNotNone(rule, outcome)
            self.assertIsNotNone(response, outcome)
            self.assertRegex(rule.group(1),
                             rf"criteria\s+{concept}\s+50PercentChance\s+"
                             rf"IsMvMDefender\s+IsEngineer\b")
            self.assertIn(f"Response {rule_name}", rule.group(1))
            self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                             scenes_expected)
            rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
            self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
            self.assertIn(f'criterion "{concept}" "Concept" "{tlk}"',
                          rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0377": (35424, "1a3981b1",
                           "96e0ea2c25a4c254c9ad252f0b381da3671b1591ce1a35720a6e649fa372466a"),
            "ENGIN-0378": (35842, "2ffa0ea2",
                           "7ff95f6c1bfe50b15357c810107f3cda7130d01d9764a45dc9aa312828654851"),
            "ENGIN-0379": (43365, "6de65f64",
                           "0072f1da0cab60fb79baf273d8f8a6b215ac2e4196065b3f3365833b3b984551"),
            "ENGIN-0380": (43783, "bca7ec05",
                           "e8f33c5fc9712d6b0411e0155dce624d22a60e23c485e934ca5c818abc3bf697"),
            "ENGIN-0381": (40022, "39cca715",
                           "e4661a06fac7911cc4087d75cccf1d9a80c5ea6b56368c03fc6015c8826556e5"),
            "ENGIN-0382": (43365, "0712f587",
                           "bd758b76a2183fbc37f88c562243c5fc2807ddf9a34aca08446206669d65e5ee"),
            "ENGIN-0383": (24139, "50d59440",
                           "0de6cc979923d5ac7883d06bc93077d0889a8594a37f8a6453eee0eb76fb4673"),
        }
        scene_crcs = {(4095, "low"): 0x7fdc34cf, (4095, "high"): 0xbe9dbe4a,
                      (4096, "low"): 0x387c4e1f, (4096, "high"): 0xf93dc49a,
                      (4097, "low"): 0x051c67af, (4097, "high"): 0xc45ded2a,
                      (4098, "low"): 0x874cf07e, (4098, "high"): 0x460d7afb,
                      (4099, "low"): 0xba2cd9ce, (4099, "high"): 0x7b6d534b,
                      (4100, "low"): 0x3644e1c3, (4100, "high"): 0xf7056b46,
                      (4321, "low"): 0xd1737851, (4321, "high"): 0x1032f2d4}
        for line_id, (number, event_name, rule_name, concept, tlk, outcome) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn(f"input/scripts/talker/engineer.txt#Rule {rule_name}",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn(("src/game/shared/mp_shareddefs.h#L146"
                               if outcome == "win" else
                               "src/game/shared/mp_shareddefs.h#L147"), row["ownership_evidence"])
                self.assertIn(("src/game/shared/mp_shareddefs.cpp#L137"
                               if outcome == "win" else
                               "src/game/shared/mp_shareddefs.cpp#L138"),
                              row["ownership_evidence"])

    def test_engineer_mvm_wave_start_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.engineer_mvm_wave_start.01"}
        expected = {"ENGIN-0384": (4109, "engineer_mvm_wave_start01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "engineer", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/engineer.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "249a7aee")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMWaveStartEngineer\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMWaveStartEngineer\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMWaveStart\s+50PercentChance\s+"
                         r"IsMvMDefender\s+IsEngineer\b")
        self.assertIn("Response MvMWaveStartEngineer", rule.group(1))
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Engineer/low/4109.vcd"])
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMWaveStart" "Concept" "TLK_MVM_WAVE_START"',
                      rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "ENGIN-0384": (40440, "c28ee231",
                           "fa323a7f256d12489ee4fc0e32f5b73e0e3bd3cf67e60fe840505d52fd2e71af"),
        }
        scene_crcs = {(4109, "low"): 0x3b5483b2, (4109, "high"): 0xfa150937}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Engineer/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/engineer.txt#Rule MvMWaveStartEngineer",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Engineer/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L145", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L136", row["ownership_evidence"])

    def test_heavy_mvm_ask_ready_stays_unresolved_without_talker_rule_binding(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.heavy_mvm_ask_ready.01"}
        expected = {"HEAVY-0329": (3954, "heavy_mvm_ask_ready01"),
                    "HEAVY-0330": (3955, "heavy_mvm_ask_ready02"),
                    "HEAVY-0331": (3956, "heavy_mvm_ask_ready03"),
                    "HEAVY-0332": (4053, "heavy_mvm_ask_ready04")}
        self.assertEqual(set(selected), set(expected))
        # Honest gap: these waves are spoken by shipped scenes
        # scenes/Player/Heavy/{low,high}/<n>.vcd, but no shipped talker rule
        # references those scenes, and the concept enum has no ask-ready entry
        # at all.  The only provable playback path is the class-formatted loose
        # soundscript "<class>.ReadyMvM" played by CTFPlayer::PlayReadySound,
        # which names no scene and therefore cannot tie a take to a talker
        # Response.  Without that binding the owner stays open.
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        talkers = {path.name: path.read_text(encoding="utf-8")
                   for path in sorted((ROOT / "input/scripts/talker").glob("*.txt"))}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                self.assertEqual(row["disposition"], "unresolved_source_owner_review")
                self.assertEqual(row["performer"], "unknown")
                self.assertEqual(row["ownership_evidence"], "unknown")
                self.assertEqual(row["current_variant"], "mvm_normal")
                # The wave really is in a Heavy scene, but no rule points at it.
                scene_path = f"scenes/Player/Heavy/low/{number}.vcd"
                scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                self.assertEqual(scenes[scene_crc].sounds, [event_name])
                for talker_name, text in talkers.items():
                    self.assertNotIn(f"/{number}.vcd", text, talker_name)
                    self.assertNotIn(event_name, text, talker_name)
        # The loose soundscript that does ship the wave is class-formatted, so
        # it cannot be claimed as a per-take Response either.
        player_bytes = (ROOT / "input/scripts/game_sounds_player.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(player_bytes):08x}", "e2e3b64a")
        player = player_bytes.decode("utf-8")
        self.assertIn('"Heavy.ReadyMvM"', player)
        for event_name in ("heavy_mvm_ask_ready01", "heavy_mvm_ask_ready02",
                           "heavy_mvm_ask_ready03", "heavy_mvm_ask_ready04"):
            self.assertIn(f'"vo/{event_name}.mp3"', player)

    def test_heavy_mvm_bomb_destroyed_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.heavy_mvm_bomb_destroyed.01"}
        # The recording is labelled *_bomb_destroyed01, but the shipped scene
        # that speaks it (4009) is the MvMBombDroppedHeavy response, i.e. the
        # audible concept is MP_CONCEPT_MVM_BOMB_DROPPED.
        expected = {"HEAVY-0333": (4009, "heavy_mvm_bomb_destroyed01")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "heavy", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/heavy.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "d88c6b12")
        talker = talker_bytes.decode("utf-8")
        rule = re.search(r"\bRule MvMBombDroppedHeavy\s*\{([^}]+)\}", talker)
        response = re.search(r"\bResponse MvMBombDroppedHeavy\s*\{([^}]+)\}", talker)
        self.assertIsNotNone(rule)
        self.assertIsNotNone(response)
        self.assertRegex(rule.group(1),
                         r"criteria\s+ConceptMvMBombDropped\s+5PercentChance\s+"
                         r"IsMvMDefender\s+IsHeavy\b")
        self.assertIn("Response MvMBombDroppedHeavy", rule.group(1))
        self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                         ["scenes/Player/Heavy/low/4009.vcd"])
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMBombDropped" "Concept" "TLK_MVM_BOMB_DROPPED"',
                      rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "HEAVY-0333": (26647, "cb22178a",
                           "b1aabb7dc9ed11e77b72fdc7a1218f7d88e7edc0bf379a6a02009b06d0c63f85"),
        }
        scene_crcs = {(4009, "low"): 0x586c8ecf, (4009, "high"): 0xbe1f3791}
        for line_id, (number, event_name) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Heavy/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn("input/scripts/talker/heavy.txt#Rule MvMBombDroppedHeavy",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Heavy/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/tf/entity_capture_flag.cpp#L2128-L2131",
                              row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L119", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L110", row["ownership_evidence"])

    def test_heavy_mvm_bomb_see_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.heavy_mvm_bomb_see.01"}
        # 4003 is only in MvMBombPickupHeavy; 4004 is shared by
        # MvMFirstBombPickupHeavy and MvMBombPickupHeavy.
        expected = {"HEAVY-0334": (4003, "heavy_mvm_bomb_see01",
                                   ["MvMBombPickupHeavy"]),
                    "HEAVY-0335": (4004, "heavy_mvm_bomb_see02",
                                   ["MvMFirstBombPickupHeavy", "MvMBombPickupHeavy"])}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "heavy", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/heavy.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "d88c6b12")
        talker = talker_bytes.decode("utf-8")
        responses = {"MvMBombPickupHeavy": ["scenes/Player/Heavy/low/4003.vcd",
                                            "scenes/Player/Heavy/low/4004.vcd"],
                     "MvMFirstBombPickupHeavy": ["scenes/Player/Heavy/low/4004.vcd"]}
        criteria = {"MvMBombPickupHeavy": ("ConceptMvMBombPickup",
                                           "TLK_MVM_BOMB_PICKUP", "5PercentChance"),
                    "MvMFirstBombPickupHeavy": ("ConceptMvMFirstBombPickup",
                                                "TLK_MVM_FIRST_BOMB_PICKUP", "5PercentChance")}
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        for rule_name, scenes_expected in responses.items():
            concept, tlk, chance = criteria[rule_name]
            rule = re.search(rf"\bRule {rule_name}\s*\{{([^}}]+)\}}", talker)
            response = re.search(rf"\bResponse {rule_name}\s*\{{([^}}]+)\}}", talker)
            self.assertIsNotNone(rule, rule_name)
            self.assertIsNotNone(response, rule_name)
            self.assertRegex(rule.group(1),
                             rf"criteria\s+{concept}\s+{chance}\s+"
                             rf"IsMvMDefender\s+IsHeavy\b")
            self.assertIn(f"Response {rule_name}", rule.group(1))
            self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                             scenes_expected)
            self.assertIn(f'criterion "{concept}" "Concept" "{tlk}"',
                          rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "HEAVY-0334": (20796, "5ef75fb8",
                           "c9dff77a6205286c6be7464fada860b6bfcc092f7c038a80ecba8431c1dacdd7"),
            "HEAVY-0335": (41276, "e8f3b088",
                           "96792f2928b5fc4a6ca3d6a5263d0024f150e479b5d5299bb74cc79e0bb36dc5"),
        }
        scene_crcs = {(4003, "low"): 0x12dc966e, (4003, "high"): 0xf4af2f30,
                      (4004, "low"): 0xa0fc4a7e, (4004, "high"): 0x468ff320}
        for line_id, (number, event_name, rule_names) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Heavy/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                for rule_name in rule_names:
                    self.assertIn(f"input/scripts/talker/heavy.txt#Rule {rule_name}",
                                  row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Heavy/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/shared/tf/entity_capture_flag.cpp#L1461-L1485",
                              row["ownership_evidence"])

    def test_heavy_mvm_bomb_upgrade_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.heavy_mvm_bomb_upgrade.01"}
        expected = {"HEAVY-0336": (4005, "heavy_mvm_bomb_upgrade01",
                                   "MvMBombCarrierUpgrade1Heavy",
                                   "ConceptMvMBombCarrierUpgrade1",
                                   "TLK_MVM_BOMB_CARRIER_UPGRADE1",
                                   "shared/mp_shareddefs.h#L120",
                                   "shared/mp_shareddefs.cpp#L111",
                                   "tf_bot_deliver_flag.cpp#L124-L138"),
                    "HEAVY-0337": (4006, "heavy_mvm_bomb_upgrade02",
                                   "MvMBombCarrierUpgrade2Heavy",
                                   "ConceptMvMBombCarrierUpgrade2",
                                   "TLK_MVM_BOMB_CARRIER_UPGRADE2",
                                   "shared/mp_shareddefs.h#L121",
                                   "shared/mp_shareddefs.cpp#L112",
                                   "tf_bot_deliver_flag.cpp#L141-L170")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "heavy", "mvm_normal"))
        talker_bytes = (ROOT / "input/scripts/talker/heavy.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "d88c6b12")
        talker = talker_bytes.decode("utf-8")
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        for number, event_name, rule_name, concept, tlk, _, _, _ in expected.values():
            rule = re.search(rf"\bRule {rule_name}\s*\{{([^}}]+)\}}", talker)
            response = re.search(rf"\bResponse {rule_name}\s*\{{([^}}]+)\}}", talker)
            self.assertIsNotNone(rule, rule_name)
            self.assertIsNotNone(response, rule_name)
            self.assertRegex(rule.group(1),
                             rf"criteria\s+{concept}\s+5PercentChance\s+"
                             rf"IsMvMDefender\s+IsHeavy\b")
            self.assertIn(f"Response {rule_name}", rule.group(1))
            self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                             [f"scenes/Player/Heavy/low/{number}.vcd"])
            self.assertIn(f'criterion "{concept}" "Concept" "{tlk}"',
                          rules_bytes.decode("utf-8"))
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "HEAVY-0336": (42947, "c680d104",
                           "fb062a5bd431f488321e2e46af58a3e8bdb88d5d395483fae2216917d61883ce"),
            "HEAVY-0337": (45455, "a15b0cae",
                           "aeb18d232009388516ce72e3f40ce61916cadce5058f042e1a2b83cb18009d1f"),
        }
        scene_crcs = {(4005, "low"): 0x9d9c63ce, (4005, "high"): 0x7befda90,
                      (4006, "low"): 0xda3c191e, (4006, "high"): 0x3c4fa040}
        for line_id, (number, event_name, rule_name, concept, tlk, header, impl,
                      emitter) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Heavy/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn(f"input/scripts/talker/heavy.txt#Rule {rule_name}",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Heavy/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/" + header, row["ownership_evidence"])
                self.assertIn("src/game/" + impl, row["ownership_evidence"])
                self.assertIn("src/game/server/tf/bot/behavior/scenario/"
                              "capture_the_flag/" + emitter, row["ownership_evidence"])

    def test_heavy_mvm_class_is_dead_has_exact_class_scene_sound_wave_chain(self) -> None:
        from run.bootstrap import discover_game_installation
        from srctools.choreo import Entry, parse_scenes_image
        from srctools.vpk import VPK

        selected = {r["id"]: r for r in self._cards()
                    if r["group_id"] == "T6.59.heavy_mvm_class_is_dead.01"}
        # Each take answers one victim class: 3962 (Engineer) through 3969
        # (Medic), matching the order the talker file lists the rules in.
        expected = {"HEAVY-0338": (3962, "heavy_mvm_class_is_dead01", "Engineer"),
                    "HEAVY-0339": (3963, "heavy_mvm_class_is_dead02", "Spy"),
                    "HEAVY-0340": (3964, "heavy_mvm_class_is_dead03", "Scout"),
                    "HEAVY-0341": (3965, "heavy_mvm_class_is_dead04", "Heavy"),
                    "HEAVY-0342": (3966, "heavy_mvm_class_is_dead05", "Demoman"),
                    "HEAVY-0343": (3967, "heavy_mvm_class_is_dead06", "Sniper"),
                    "HEAVY-0344": (3968, "heavy_mvm_class_is_dead07", "Pyro"),
                    "HEAVY-0345": (3969, "heavy_mvm_class_is_dead08", "Medic")}
        self.assertEqual(set(selected), set(expected))
        for row in selected.values():
            self.assertEqual((row["disposition"], row["performer"], row["current_variant"]),
                             ("source_verified_owner_pending_adoption", "heavy", "mvm_normal"))
        # CTFPlayer::Event_Killed speaks MP_CONCEPT_MVM_DEFENDER_DIED to every
        # human PVE defender when a defender dies (with the victim's class as
        # the victimclass parameter), and the talker rules below restrict the
        # responses to a Heavy defender.
        talker_bytes = (ROOT / "input/scripts/talker/heavy.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(talker_bytes):08x}", "d88c6b12")
        talker = talker_bytes.decode("utf-8")
        rules_bytes = (ROOT / "input/scripts/talker/response_rules.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(rules_bytes):08x}", "f2fba202")
        self.assertIn('criterion "ConceptMvMDefenderDied" "Concept" "TLK_MVM_DEFENDER_DIED"',
                      rules_bytes.decode("utf-8"))
        for number, event_name, victim in expected.values():
            rule_name = f"MvMDefenderDied{victim}Heavy"
            rule = re.search(rf"\bRule {rule_name}\s*\{{([^}}]+)\}}", talker)
            response = re.search(rf"\bResponse {rule_name}\s*\{{([^}}]+)\}}", talker)
            self.assertIsNotNone(rule, rule_name)
            self.assertIsNotNone(response, rule_name)
            self.assertRegex(rule.group(1),
                             rf"criteria\s+ConceptMvMDefenderDied\s+50PercentChance\s+"
                             rf"IsMvMDefender\s+IsVictim{victim}\s+IsHeavy\b")
            self.assertIn(f"Response {rule_name}", rule.group(1))
            self.assertEqual(re.findall(r'scene\s+"([^"]+)"', response.group(1)),
                             [f"scenes/Player/Heavy/low/{number}.vcd"])
        game = discover_game_installation()
        with VPK(Path(game["game_root"]) / "tf/tf2_misc_dir.vpk") as archive:
            image = archive["scenes/scenes.image"]
            self.assertEqual(f"{image.crc:08x}", "ddc08fe3")
            scenes = parse_scenes_image(io.BytesIO(image.read()))
        sound_bytes = (ROOT / "input/scripts/game_sounds_vo.txt").read_bytes()
        self.assertEqual(f"{zlib.crc32(sound_bytes):08x}", "5a5df3eb")
        sounds = Keyvalues.parse(sound_bytes.decode("utf-8"))
        wave_bytes = {
            "HEAVY-0338": (35424, "51319a5b",
                           "176d99c9846a026faaaaac9f106cf18f52728e03f54922e31861bb942ef085f7"),
            "HEAVY-0339": (28319, "68fbbbc2",
                           "304ab0b621e71e8edb83af2ac4589a61d908b29c06dd76d7e33602e9b69be852"),
            "HEAVY-0340": (30409, "fa6bdf74",
                           "651c7a029b535a2feb2d8795453ab1cd94016de95e5e72b8eb049ca592e8a8c4"),
            "HEAVY-0341": (25393, "f2ea372e",
                           "48aeea634becaceb675305f98cd7230abad61d77b42d53548731a559800743bd"),
            "HEAVY-0342": (25811, "3f44cee7",
                           "28586b358d7ca731e8c04e41c42eae244b71986db01dbfdc7c04671553bffcfd"),
            "HEAVY-0343": (27065, "9f70aab6",
                           "f1ae32dffdb20612ce9fc785cbb237ff102e3d4c4fb3a0474442656fe2ae7886"),
            "HEAVY-0344": (29991, "70c58e52",
                           "1660dfc7722cdeae8e7d95cdf0a7098b6365465e1161857bb1782c40d0a10675"),
            "HEAVY-0345": (27483, "a93d4aad",
                           "7702d6303586078b3349a002439048477803dc2667a504f07898fb246f19943a"),
        }
        scene_crcs = {(3962, "low"): 0x66b81009, (3962, "high"): 0x80cba957,
                      (3963, "low"): 0x5bd839b9, (3963, "high"): 0xbdab80e7,
                      (3964, "low"): 0xe9f8e5a9, (3964, "high"): 0x0f8b5cf7,
                      (3965, "low"): 0xd498cc19, (3965, "high"): 0x32eb7547,
                      (3966, "low"): 0x9338b6c9, (3966, "high"): 0x754b0f97,
                      (3967, "low"): 0xae589f79, (3967, "high"): 0x482b2627,
                      (3968, "low"): 0x2c0808a8, (3968, "high"): 0xca7bb1f6,
                      (3969, "low"): 0x11682118, (3969, "high"): 0xf71b9846}
        for line_id, (number, event_name, victim) in expected.items():
            row = selected[line_id]
            with self.subTest(line_id=line_id):
                for lod in ("low", "high"):
                    scene_path = f"scenes/Player/Heavy/{lod}/{number}.vcd"
                    scene_crc = Entry(scene_path, 0, 0, 0, [], None).checksum
                    self.assertEqual(scene_crc, scene_crcs[(number, lod)])
                    self.assertEqual(scenes[scene_crc].sounds, [event_name])
                event = sounds.find_key(event_name)
                self.assertEqual(event["wave"], row["path"].removeprefix("sound/"))
                self.assertEqual(event["channel"], "CHAN_VOICE")
                self.assertEqual(event["pitch"], "PITCH_NORM")
                raw = (ROOT / "input" / row["path"]).read_bytes()
                length, crc, sha = wave_bytes[line_id]
                self.assertEqual(len(raw), length)
                self.assertEqual(f"{zlib.crc32(raw):08x}", crc)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), sha)
                self.assertEqual(row["source_wave_evidence"],
                                 f"input/scripts/game_sounds_vo.txt#{event_name}")
                self.assertIn(f"input/scripts/talker/heavy.txt#Rule MvMDefenderDied{victim}Heavy",
                              row["ownership_evidence"])
                self.assertIn(f"tf2_misc_dir.vpk#scenes/scenes.image@crc32=ddc08fe3#"
                              f"scenes/Player/Heavy/low/{number}.vcd", row["ownership_evidence"])
                self.assertIn("f7242ec8987cff9324801ada45c23f651b5b1605", row["ownership_evidence"])
                self.assertIn("src/game/server/tf/tf_player.cpp#L12841-L12874",
                              row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.h#L123", row["ownership_evidence"])
                self.assertIn("src/game/shared/mp_shareddefs.cpp#L114", row["ownership_evidence"])


class VariantProfilesTests(unittest.TestCase):
    @staticmethod
    def _write_wave(path: Path, hz: float, *, upper_harmonic: float = 0) -> None:
        rate = 44100
        t = np.arange(rate, dtype=np.float64) / rate
        signal = 0.35 * np.sin(2 * np.pi * hz * t)
        signal += upper_harmonic * np.sin(2 * np.pi * 3000 * t)
        samples = np.asarray(np.clip(signal, -1, 1) * 32767, dtype='<i2')
        with wave.open(str(path), 'wb') as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(rate)
            handle.writeframes(samples.tobytes())

    @staticmethod
    def _high_low_ratio(path: Path) -> float:
        with wave.open(str(path), 'rb') as handle:
            samples = np.frombuffer(handle.readframes(handle.getnframes()), dtype='<i2').astype(float)
            sr = handle.getframerate()
        power = abs(np.fft.rfft(samples * np.hanning(len(samples)))) ** 2
        freqs = np.fft.rfftfreq(len(samples), 1 / sr)
        return float(power[(freqs >= 1500) & (freqs <= 7600)].sum() /
                     power[(freqs >= 100) & (freqs < 1500)].sum())

    def test_classifies_canonical_path_and_speaker_variants(self) -> None:
        self.assertEqual(classify_line_variant("mvm/mght/scout/attack1.mp3"), "mvm_giant")
        self.assertEqual(classify_line_variant("scout_mvm_m_attack.mp3"), "mvm_giant")
        self.assertEqual(classify_line_variant("mvm/norm/scout/attack1.mp3"), "mvm_normal")
        self.assertEqual(classify_line_variant("soldier_mvm_attack.mp3"), "mvm_normal")
        self.assertEqual(classify_line_variant("compmode/cm_scout_ready.mp3"), "compmode")
        self.assertEqual(classify_line_variant("cm_scout_ready.mp3"), "compmode")
        self.assertEqual(classify_line_variant("bot_worker/attack.mp3", speaker="bot_worker"),
                         "mvm_normal")
        self.assertEqual(classify_line_variant("scout/attack.mp3"), "base")

    def test_source_verified_mvm_callouts_keep_the_ordinary_speaker_profile(self) -> None:
        # Exact game soundscript waves: 15 Announcer.MVM_* waves plus the 14
        # class giant-callout waves (ConceptMvMGiantCallout).  Their files are
        # spoken by the named ordinary class/Administrator voice, not robots.
        expected_ids = {
            *(f"ADMIN-{number:04d}" for number in range(197, 212)),
            *(f"ENGIN-{number:04d}" for number in range(344, 347)),
            *(f"HEAVY-{number:04d}" for number in range(361, 365)),
            *(f"MEDIC-{number:04d}" for number in range(189, 192)),
            *(f"SOLDI-{number:04d}" for number in range(961, 965)),
        }
        entries = by_line_id()
        self.assertEqual(len(expected_ids), 29)
        self.assertTrue(expected_ids <= entries.keys())
        for line_id in expected_ids:
            entry = entries[line_id]
            self.assertEqual(classify_line_variant(entry.rel_path, speaker=entry.speaker), "base",
                             line_id)

        # Fixed active-census totals detect any unreviewed routing changes.
        active = [entry for entry in build_path_map() if entry.verdict == "translate"]
        self.assertEqual(len(active), 11933)
        counts = Counter(classify_line_variant(entry.rel_path, speaker=entry.speaker)
                         for entry in active)
        self.assertEqual(counts, {"base": 6897, "mvm_normal": 2816,
                                  "mvm_giant": 1294, "compmode": 926})

        controls = {
            "ADMIN-0212": "mvm_normal", "ADMIN-0217": "mvm_normal",
            "MEDIC-0129": "mvm_normal", "MEDIC-0196": "mvm_normal",
            "SNIPE-0920": "mvm_normal",
        }
        for line_id, variant in controls.items():
            entry = entries[line_id]
            self.assertEqual(classify_line_variant(entry.rel_path, speaker=entry.speaker), variant,
                             line_id)
        self.assertEqual(classify_line_variant("mvm/norm/engineer_mvm_robot01.mp3", speaker="engineer"),
                         "mvm_normal")
        self.assertEqual(classify_line_variant("mvm/mght/scout_mvm_giant_robot01.mp3", speaker="scout"),
                         "mvm_giant")
        self.assertEqual(resolve_line_dsp_variant("pyro/taunt.mp3", speaker="pyro"), "pyro_mask")
        self.assertEqual(classify_line_variant("bot_worker/attack.mp3", speaker="bot_worker"),
                         "mvm_normal")
        self.assertEqual(classify_line_variant("compmode/cm_scout_ready.mp3", speaker="scout"),
                         "compmode")

    def test_census_accounts_for_catalogue_and_speaker_variant_pairs(self) -> None:
        counts = census_variants()
        self.assertEqual(sum(counts.values()), 12728)
        self.assertEqual(counts["compmode"], 926)
        self.assertGreaterEqual(counts["mvm_normal"] + counts["mvm_giant"], 4041)
        pairs = counts.by_speaker_variant
        self.assertEqual(sum(pairs.values()), 12728)
        self.assertGreater(pairs[("bot_worker", "mvm_normal")], 0)

    def test_compmode_uses_base_profile_without_robot_dsp(self) -> None:
        spec = VARIANT_SPECS["compmode"]
        self.assertEqual(spec.profile_mode, "same_profile")
        self.assertEqual(spec.ffmpeg_filter, "")
        self.assertEqual(spec.pitch_semitones, 0)

    def test_mvm_profiles_use_robot_dsp_and_giant_pitch_shift(self) -> None:
        for variant in ("mvm_normal", "mvm_giant"):
            self.assertEqual(VARIANT_SPECS[variant].profile_mode, "robot_variant_dsp")
            self.assertTrue(VARIANT_SPECS[variant].ffmpeg_filter)
        self.assertLess(VARIANT_SPECS["mvm_normal"].pitch_semitones, -6)
        self.assertLess(VARIANT_SPECS["mvm_giant"].pitch_semitones, -12)

    def test_f0_tracker_and_mvm_ratio_track_pitch_and_clamp(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / 'thirdparty/tmp') as temp:
            directory = Path(temp)
            for hz in (60, 150, 300):
                self._write_wave(directory / f'{hz}.wav', hz)
                self.assertAlmostEqual(estimate_voiced_f0_hz(directory / f'{hz}.wav'), hz, delta=6)
            self.assertAlmostEqual(SPEAKER_NORMAL_F0_HZ['scout'], 299.065, delta=.001)
            self.assertAlmostEqual(compute_mvm_pitch_ratio(directory / '150.wav', 'scout'), .502, delta=.02)
            self.assertEqual(compute_mvm_pitch_ratio(directory / '60.wav', 'scout'), .45)
            self.assertEqual(compute_mvm_pitch_ratio(directory / '300.wav', 'scout', variant='mvm_giant'), .65)
            self.assertEqual(compute_mvm_pitch_ratio(directory / '60.wav', 'scout', variant='mvm_giant'), .38)
            self.assertEqual(compute_mvm_pitch_ratio(None, 'scout'), .64)
            self.assertEqual(compute_mvm_pitch_ratio(None, 'scout', variant='mvm_giant'), .44)

    def test_f0_tracker_rejects_unvoiced_input(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / 'thirdparty/tmp') as temp:
            silent = Path(temp) / 'silence.wav'
            self._write_wave(silent, 150)
            with wave.open(str(silent), 'wb') as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(44100)
                handle.writeframes(bytes(44100 * 2))
            self.assertIsNone(estimate_voiced_f0_hz(silent))
            self.assertEqual(compute_mvm_pitch_ratio(silent, 'scout'), .64)

    def test_giant_filter_chains_valid_atempo_and_preserves_duration(self) -> None:
        filter_chain = build_mvm_ffmpeg_filter(.44, giant=True)
        tempos = [float(part.split('=')[1]) for part in filter_chain.split(',')
                  if part.startswith('atempo=')]
        self.assertGreater(len(tempos), 1)
        self.assertTrue(all(.5 <= part <= 2 for part in tempos))
        self.assertAlmostEqual(math.prod(tempos), 1 / .44, delta=.00001)
        self.assertIn('aecho=', filter_chain)
        with tempfile.TemporaryDirectory(dir=ROOT / 'thirdparty/tmp') as temp:
            directory = Path(temp)
            source, target = directory / 'source.wav', directory / 'giant.wav'
            self._write_wave(source, 300)
            self.assertEqual(apply_variant_dsp(source, target, 'mvm_giant'), target)
            with wave.open(str(target)) as handle:
                self.assertAlmostEqual(handle.getnframes() / handle.getframerate(), 1., delta=.08)

    def test_reference_aware_mvm_dsp_lowers_pitch_and_reports_measurement(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / 'thirdparty/tmp') as temp:
            directory = Path(temp)
            source, reference, target = (directory / name for name in ('source.wav', 'english.wav', 'robot.wav'))
            self._write_wave(source, 300)
            self._write_wave(reference, 150)
            result = apply_variant_dsp(source, target, 'mvm_normal',
                                       english_reference_path=reference, speaker='scout')
            self.assertEqual(result['output_path'], target)
            self.assertAlmostEqual(result['english_f0_hz'], 150, delta=4)
            self.assertAlmostEqual(result['pitch_ratio'], .50, delta=.02)
            self.assertAlmostEqual(estimate_voiced_f0_hz(target), 150, delta=18)
            with wave.open(str(target)) as handle:
                self.assertAlmostEqual(handle.getnframes() / handle.getframerate(), 1., delta=.08)

    def test_pyro_mask_reduces_high_frequency_ratio_on_human_only(self) -> None:
        self.assertEqual(classify_line_variant('pyro_attack.wav', speaker='pyro'), 'base')
        self.assertEqual(resolve_line_dsp_variant('pyro_attack.wav', speaker='pyro'), 'pyro_mask')
        self.assertEqual(resolve_line_dsp_variant('mvm/norm/pyro_mvm_attack.wav', speaker='pyro'), 'mvm_normal')
        with tempfile.TemporaryDirectory(dir=ROOT / 'thirdparty/tmp') as temp:
            directory = Path(temp)
            source, target = directory / 'human.wav', directory / 'masked.wav'
            self._write_wave(source, 300, upper_harmonic=.25)
            self.assertEqual(apply_variant_dsp(source, target, 'pyro_mask'), target)
            self.assertLess(self._high_low_ratio(target), .2 * self._high_low_ratio(source))
            with wave.open(str(target)) as handle:
                self.assertAlmostEqual(handle.getnframes() / handle.getframerate(), 1., delta=.02)

    def test_mvm_dsp_outputs_valid_non_silent_mono_44100_wav(self) -> None:
        staging = ROOT / "bin/staging"
        with tempfile.TemporaryDirectory(dir=staging) as temporary:
            directory = Path(temporary)
            source = directory / "source.wav"
            samples = [int(7000 * math.sin(2 * math.pi * 440 * i / 44100))
                       for i in range(44100 // 2)]
            with wave.open(str(source), "wb") as handle:
                handle.setnchannels(1)
                handle.setsampwidth(2)
                handle.setframerate(44100)
                handle.writeframes(struct.pack(f"<{len(samples)}h", *samples))

            for variant in ("mvm_normal", "mvm_giant"):
                target = directory / f"{variant}.wav"
                result = apply_variant_dsp(source, target, variant)
                self.assertEqual(result, target)
                with wave.open(str(target), "rb") as handle:
                    self.assertEqual(handle.getnchannels(), 1)
                    self.assertEqual(handle.getframerate(), 44100)
                    self.assertEqual(handle.getsampwidth(), 2)
                    output = handle.readframes(handle.getnframes())
                self.assertTrue(any(output), f"{variant} output is silent")

    def test_base_and_compmode_copy_audio_without_alteration(self) -> None:
        with tempfile.TemporaryDirectory(dir=ROOT / "bin/staging") as temporary:
            directory = Path(temporary)
            source = directory / "source.wav"
            original = b"unchanged source bytes"
            source.write_bytes(original)
            for variant in ("base", "compmode"):
                target = directory / f"{variant}.wav"
                self.assertEqual(apply_variant_dsp(source, target, variant), target)
                self.assertEqual(target.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
