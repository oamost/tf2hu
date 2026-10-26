"""Repeatable subjective listening samples, verdicts, and in-game checks."""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from pathlib import Path

from qa.accent_directions import _evenly

ROOT = Path(__file__).resolve().parent.parent
CORPUS = ROOT / "translation"
RUBRIC_DIMENSIONS = ("character_identity", "hungarian_naturalness", "humour_and_register",
                     "timing_and_pacing", "audio_cleanliness")
_FIELDS = ("line_id", "speaker", "reviewer", *RUBRIC_DIMENSIONS, "notes")


@dataclass(frozen=True)
class SubjectiveVerdict:
    line_id: str
    speaker: str
    reviewer: str
    character_identity: int
    hungarian_naturalness: int
    humour_and_register: int
    timing_and_pacing: int
    audio_cleanliness: int
    notes: str = ""

    def mean_score(self) -> float:
        return sum(getattr(self, dimension) for dimension in RUBRIC_DIMENSIONS) / len(RUBRIC_DIMENSIONS)

    def passed(self) -> bool:
        scores = [getattr(self, dimension) for dimension in RUBRIC_DIMENSIONS]
        return self.mean_score() >= 4.0 and min(scores) >= 3

    def problems(self) -> list[str]:
        problems = []
        if not self.line_id.strip(): problems.append("line_id is empty")
        if not self.speaker.strip(): problems.append("speaker is empty")
        if not self.reviewer.strip(): problems.append("reviewer is empty")
        for dimension in RUBRIC_DIMENSIONS:
            value = getattr(self, dimension)
            if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 5:
                problems.append(f"{dimension} must be an integer from 1 to 5")
        return problems


def build_spot_check_sample(*, per_speaker: int = 5) -> list[dict]:
    if per_speaker < 0:
        raise ValueError("per_speaker must be non-negative")
    selected = []
    for path in sorted(CORPUS.glob("*.tsv")):
        with path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle, delimiter="\t"))
        rows.sort(key=lambda row: row["id"])
        if per_speaker == 0 or not rows:
            continue
        lengths = [len(row["hungarian"].split()) for row in rows]
        ordered = sorted(zip(lengths, rows), key=lambda pair: (pair[0], pair[1]["id"]))
        groups = [ [ordered[0][1]], [ordered[len(ordered)//2][1]], [ordered[-1][1]],
                   [r for r in rows if r["tags"].strip()],
                   [r for r in rows if "?" in r["hungarian"] or any(w in r["hungarian"].lower() for w in ("gyerünk", "figyelj", "hívás"))] ]
        picks = []
        for group in groups:
            options = [row for row in group if row not in picks]
            if options:
                picks.extend(_evenly(options, 1))
        if len(picks) < per_speaker:
            candidates = [r for r in rows if r not in picks]
            picks.extend(_evenly(candidates, min(per_speaker-len(picks), len(candidates))))
        selected.extend({"speaker": path.stem, "line_id": row["id"], "path": row["path"],
                         "hungarian": row["hungarian"], "tags": row["tags"]}
                        for row in picks[:per_speaker])
    return selected


def write_signoff_tsv(verdicts: list[SubjectiveVerdict], path: str | Path) -> str:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    from io import StringIO
    stream = StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=_FIELDS, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    for verdict in verdicts:
        if verdict.problems():
            raise ValueError("invalid verdict: " + "; ".join(verdict.problems()))
        writer.writerow(asdict(verdict))
    text = stream.getvalue()
    target.write_text(text, encoding="utf-8", newline="")
    return text


def load_signoff_tsv(path: str | Path) -> list[SubjectiveVerdict]:
    with Path(path).open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        if reader.fieldnames != list(_FIELDS):
            raise ValueError("unexpected sign-off TSV header")
        verdicts = [SubjectiveVerdict(**{**row, **{d: int(row[d]) for d in RUBRIC_DIMENSIONS}})
                    for row in reader]
    invalid = [p for verdict in verdicts for p in verdict.problems()]
    if invalid:
        raise ValueError("invalid sign-off TSV: " + "; ".join(invalid))
    return verdicts


def summarize_signoffs(verdicts: list[SubjectiveVerdict]) -> dict:
    means = {}
    for speaker in sorted({v.speaker for v in verdicts}):
        values = [v.mean_score() for v in verdicts if v.speaker == speaker]
        means[speaker] = sum(values) / len(values)
    passed = sum(v.passed() for v in verdicts)
    return {"total_reviewed": len(verdicts), "pass_count": passed,
            "fail_count": len(verdicts)-passed, "per_speaker_mean_scores": means,
            "ready": bool(verdicts) and all(v.passed() for v in verdicts)}


INGAME_CHECKLIST: tuple[dict, ...] = (
    {"step": "Overlay presence", "verify": "tf/custom/tf2hu_dub/sound/vo/ and tf2hu_manifest.tsv via run/install_dub.py --action verify", "speakers": ("scout", "soldier", "pyro", "demoman", "heavy", "engineer", "medic", "sniper", "spy", "administrator", "pauling", "bot_worker", "merasmus", "bombinomicon", "redmond", "blutarch", "mann_brothers", "wheatley")},
    {"step": "Console audio reload", "verify": "Run snd_restart; snd_rebuildaudiocache; confirm zero missing-wave or invalid-sample-rate errors", "speakers": ()},
    {"step": "Nine-class voice menus", "verify": "Test Z, X and C voice commands for scout, soldier, pyro, demoman, heavy, engineer, medic, sniper and spy", "speakers": ("scout", "soldier", "pyro", "demoman", "heavy", "engineer", "medic", "sniper", "spy")},
    {"step": "Administrator and objective announcements", "verify": "Round-start countdown, point capture, payload progress and overtime", "speakers": ("administrator",)},
    {"step": "Miss Pauling contract briefings", "verify": "plng_contract_* and toughbreak/ lines", "speakers": ("pauling",)},
    {"step": "MvM waves and callouts", "verify": "mvm/norm/, mvm/mght/ and bot_worker lines", "speakers": ("bot_worker",)},
    {"step": "Halloween bosses and event voices", "verify": "merasmus, bombinomicon, redmond, blutarch, mann_brothers, wordless hhh and monoculus", "speakers": ("merasmus", "bombinomicon", "redmond", "blutarch", "mann_brothers", "hhh", "monoculus")},
    {"step": "Item voice lines", "verify": "wheatley Ap-Sap sapper idle, hack and death lines", "speakers": ("wheatley",)},
)
