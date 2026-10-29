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
                         {"unresolved_source_owner_review": 368,
                           "preserved_verified_ordinary": 29,
                           "source_verified_owner_pending_adoption": 32})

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
                                       "ENGIN-0326", "ENGIN-0327"}:
                    performer = ("engineer" if entry.line_id.startswith("ENGIN-")
                                 else "demoman")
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
